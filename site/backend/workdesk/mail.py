import hashlib
import imaplib
import os
import re
from email import policy
from email.header import decode_header
from email.parser import BytesParser
from email.utils import parseaddr
from html.parser import HTMLParser

from charset_normalizer import from_bytes
from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import NotFound, ValidationError

from .models import Attachment, MailSnapshot, Store, Ticket, User
from .selectors import ASSIGNMENT_ROLES, tickets_for, visible_to
from .services import CLOSED, activity, create_ticket

ALIASES = {name: "gb18030" for name in ("gb2312", "gbk", "gb_2312-80", "x-gbk")}
REPLY = re.compile(r"^(?:(?:re|fw|fwd|回复|答复|转发)\s*[:：]\s*)+", re.I)
RECALL = re.compile(r"^(?:recall|撤回|撤销)\s*[:：]\s*", re.I)
TICKET_NO = re.compile(r"(?<!\d)(?:20\d{10,11}|\d{6,9})(?!\d)")
META = re.compile(rb"charset\s*=\s*['\"]?([\w-]+)", re.I)
MAX_MAIL = 4 * 1024 * 1024


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = False

    def handle_starttag(self, name, attrs):
        if name in {"script", "style"}:
            self.hidden = True
        if name in {"p", "br", "div", "li", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, name):
        if name in {"script", "style"}:
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def text(self):
        return "".join(self.parts).strip()


def decode(data, charset):
    declared = (charset or "").strip().lower()
    for encoding in dict.fromkeys([ALIASES.get(declared, declared), "utf-8", "gb18030", "big5"]):
        if encoding:
            try:
                return data.decode(encoding), encoding
            except (UnicodeError, LookupError):
                continue
    guess = from_bytes(data).best()
    if guess:
        return str(guess), guess.encoding
    return data.decode("utf-8", "replace"), "utf-8-replace"


def mail_header(value):
    if not value:
        return ""
    return "".join(part if isinstance(part, str) else decode(part, charset)[0] for part, charset in decode_header(value))


def parse(raw):
    message = BytesParser(policy=policy.compat32).parsebytes(raw)
    subject = mail_header(message.get("Subject")).strip()
    sender = parseaddr(mail_header(message.get("From")))[1].lower()
    preferred = {}
    for part in message.walk():
        kind = part.get_content_type()
        if kind not in {"text/plain", "text/html"} or part.get_filename():
            continue
        payload = part.get_payload(decode=True) or b""
        preferred.setdefault(kind, (payload, part.get_content_charset()))
    payload, declared = preferred.get("text/plain", preferred.get("text/html", (b"", None)))
    html = "text/plain" not in preferred and "text/html" in preferred
    if not declared and html and (meta := META.search(payload[:2048])):
        declared = meta.group(1).decode("ascii")
    body, encoding = decode(payload, declared)
    if html:
        cleaner = TextOnly()
        cleaner.feed(body)
        body = cleaner.text()
    body = body.strip()
    return {
        "message_id": str(message.get("Message-ID") or f"sha256:{hashlib.sha256(raw).hexdigest()}").strip()[:254],
        "thread_ids": re.findall(r"<[^<>]+>", f'{message.get("In-Reply-To", "")} {message.get("References", "")}'),
        "sender": sender[:254],
        "subject": subject,
        "body": body,
        "declared": declared,
        "encoding": encoding,
        "suspect": subject.count("\ufffd") + body.count("\ufffd"),
    }


def resolve_store(user, message):
    text = f"{message['subject']} {message['body']}".casefold()
    scope = visible_to(Store.objects.select_related("group"), user)
    matches = []
    for store in scope:
        for number in [store.number, *store.aliases]:
            if re.search(r"(?<![\w-])" + re.escape(number.casefold()) + r"(?![\w-])", text):
                matches.append(store)
                break
    if len(matches) == 1:
        return matches[0], ""
    if len(matches) > 1:
        return None, "邮件包含多个门店"
    if message["sender"]:
        store = scope.filter(contact_email__iexact=message["sender"]).first()
        if store:
            return store, ""
        domain = message["sender"].rpartition("@")[2]
        if domain and any(domain in group for group in scope.values_list("group__email_domains", flat=True)):
            return None, "邮件只匹配到客户组"
    return None, "无法识别门店"


def thread_ticket(user, message, store):
    if not store:
        return None
    candidates = tickets_for(user).filter(store=store)
    snapshot = MailSnapshot.objects.filter(message_id__in=message["thread_ids"], ticket__in=candidates).order_by("-pk").first()
    if snapshot:
        return snapshot.ticket
    for number in TICKET_NO.findall(f"{message['subject']} {message['body']}"):
        ticket = candidates.filter(Q(number=number) | Q(legacy_no=number)).first()
        if ticket:
            return ticket
    return None


def sender_allowed(sender):
    values = (item.strip().lower() for item in os.getenv("MAIL_ALLOW_SENDERS", "").split(","))
    allowed = {item for item in values if item}
    domain = "@" + sender.rpartition("@")[2]
    blocked = {item.strip().lower() for item in os.getenv("MAIL_BLOCK_SENDERS", "").split(",") if item.strip()}
    return bool(sender and not ({sender, domain} & blocked) and (not allowed or {sender, domain} & allowed))


@transaction.atomic
def ingest(user, raw):
    if len(raw) > MAX_MAIL:
        raise ValidationError("邮件文件不能超过 4 MB")
    try:
        message = parse(raw)
    except (ValueError, TypeError, AttributeError, LookupError):
        message = {
            "message_id": f"sha256:{hashlib.sha256(raw).hexdigest()}", "thread_ids": [],
            "sender": "", "subject": "", "body": "", "declared": None, "encoding": "", "suspect": 1,
        }
    snapshot, created = MailSnapshot.objects.get_or_create(
        message_id=message["message_id"],
        defaults={
            "sender": message["sender"], "subject": message["subject"][:240], "body": message["body"],
            "raw": raw, "handled_by": user, "charset_info": {
                "declared": message["declared"], "used": message["encoding"], "replacement_count": message["suspect"],
            },
        },
    )
    if not created:
        return snapshot, True
    subject, body = message["subject"], message["body"]
    if message["suspect"] or not subject:
        snapshot.reason = "邮件解析或字符集需要核对"
    elif not sender_allowed(message["sender"]):
        snapshot.status, snapshot.reason = "discarded", "发件人未获准"
    else:
        store, reason = resolve_store(user, message)
        reply = REPLY.match(subject)
        recalled = RECALL.match(REPLY.sub("", subject))
        target = thread_ticket(user, message, store) if reply or recalled else None
        pattern = os.getenv("MAIL_DF_PATTERN", r"DF[-_ ]?\d{6,}")
        ref = re.search(pattern, subject, re.I) or re.search(pattern, body, re.I)
        reference = re.sub(r"[-_ ]", "", ref.group().upper()) if ref else None
        if reference and len(reference) > 80:
            reference = None
        if recalled:
            if target:
                activity(target, user, "mail_recall", "发件人撤回了邮件")
            snapshot.ticket, snapshot.status = target, "recalled"
        elif store:
            if not target and reference:
                target = tickets_for(user).filter(external_reference=reference, store=store).first()
                if not target and Ticket.objects.filter(external_reference=reference).exists():
                    snapshot.reason = "外部编号需要核对"
                    snapshot.save(update_fields=["reason"])
                    return snapshot, False
            if target:
                if target.status in CLOSED:
                    snapshot.status, snapshot.reason = "linked", "原工单已关闭，邮件原文已关联"
                else:
                    activity(target, user, "mail_reply", body[:20000])
                    attach_mail_files(snapshot, target, user)
                    snapshot.status = "linked"
                snapshot.ticket = target
            else:
                create_from_mail(snapshot, user, store, (REPLY.sub("", subject) or subject)[:200], "business", "P3", reference)
        else:
            snapshot.reason = reason
    snapshot.save(update_fields=["ticket", "status", "reason"])
    return snapshot, False


def create_from_mail(snapshot, user, store, title, category, priority, reference=None):
    ticket, _ = create_ticket(user, {
        "store": store, "title": title, "description": snapshot.body[:20000],
        "category": category, "priority": priority, "source": "mail",
        "external_reference": reference, "tags": ["DF-邮件工单"], "treatment": "df_dispatch",
    })
    attach_mail_files(snapshot, ticket, user)
    snapshot.ticket, snapshot.status = ticket, "created"
    return ticket


def attach_mail_files(snapshot, ticket, user):
    message = BytesParser(policy=policy.compat32).parsebytes(bytes(snapshot.raw))
    for part in message.walk():
        filename = part.get_filename()
        if not filename:
            continue
        try:
            name = mail_header(filename).replace("\\", "/").rsplit("/", 1)[-1][:160]
            data = part.get_payload(decode=True)
        except (ValueError, TypeError, AttributeError, LookupError):
            continue
        if name and data:
            Attachment.objects.create(
                ticket=ticket, uploaded_by=user, name=name, data=data,
                content_type=part.get_content_type()[:100],
            )
            activity(ticket, user, "attachment", name)


def snapshots_for(user):
    records = MailSnapshot.objects.defer("raw")
    if user.role == User.Role.ADMIN:
        return records
    if user.role in {User.Role.COORDINATOR, User.Role.SECOND_LINE}:
        scope = Q(handled_by=user) | Q(handled_by__skill_groups__in=user.skill_groups.all(), handled_by__zone=user.zone)
        return records.filter(scope).distinct()
    return records.filter(handled_by=user)


@transaction.atomic
def handle(user, snapshot_id, values, discard=False):
    try:
        if not snapshots_for(user).filter(pk=snapshot_id).exists():
            raise MailSnapshot.DoesNotExist
        snapshot = MailSnapshot.objects.select_for_update().get(pk=snapshot_id)
    except MailSnapshot.DoesNotExist as exc:
        raise NotFound() from exc
    if snapshot.status != "pending":
        raise ValidationError("邮件已处理")
    if discard:
        snapshot.status, snapshot.note = "discarded", values["note"]
    else:
        create_from_mail(snapshot, user, **values)
    snapshot.save(update_fields=["status", "ticket", "note"])
    return snapshot


def poll():
    host = os.getenv("MAIL_IMAP_HOST")
    if not host:
        return
    account = os.environ["MAIL_IMAP_USER"]
    password = os.environ["MAIL_IMAP_PASSWORD"]
    actor = User.objects.get(username=os.environ["MAIL_ACTOR"], role__in=ASSIGNMENT_ROLES, is_active=True)
    with imaplib.IMAP4_SSL(host, int(os.getenv("MAIL_IMAP_PORT", "993")), timeout=20) as server:
        server.login(account, password)
        status, _ = server.select(os.getenv("MAIL_IMAP_FOLDER", "INBOX"))
        if status != "OK":
            raise RuntimeError("Cannot select configured IMAP folder")
        status, ids = server.uid("search", None, "UNSEEN")
        if status != "OK":
            raise RuntimeError("Cannot search configured IMAP folder")
        for uid in ids[0].split()[:25]:
            status, data = server.uid("fetch", uid, f"(BODY.PEEK[]<0.{MAX_MAIL + 1}>)")
            if status == "OK":
                for item in data:
                    if isinstance(item, tuple):
                        if len(item[1]) <= MAX_MAIL:
                            ingest(actor, item[1])
                            server.uid("store", uid, "+FLAGS", r"(\Seen)")
                        break
