from django.urls import path

from . import views

urlpatterns = [
    path("api/v1/health", views.Health.as_view()),
    path("api/v1/auth/login", views.Login.as_view()),
    path("api/v1/auth/refresh", views.Refresh.as_view()),
    path("api/v1/me", views.Me.as_view()),
    path("api/v1/options", views.Options.as_view()),
    path("api/v1/reports/home", views.Dashboard.as_view()),
    path("api/v1/tickets", views.Tickets.as_view()),
    path("api/v1/tickets/<str:number>", views.TicketDetail.as_view()),
    path("api/v1/tickets/<str:number>/available-actions", views.AvailableActions.as_view()),
    path("api/v1/tickets/<str:number>/actions/<str:action>", views.TicketAction.as_view()),
    path("api/v1/tickets/<str:number>/messages", views.Messages.as_view()),
]

from . import config_views as config
from . import phase_views as phase

urlpatterns += [
    path("api/v1/notifications", phase.Notifications.as_view()),
    path("api/v1/tickets/<str:number>/urge", phase.Urge.as_view()),
    path("api/v1/tickets/<str:number>/attachments", phase.TicketFiles.as_view()),
    path("api/v1/tickets/<str:number>/attachments/<int:file_id>", phase.TicketFiles.as_view()),
    path("api/v1/tickets/<str:number>/device/<str:operation>", phase.DeviceFlow.as_view()),
    path("api/v1/assets", phase.Assets.as_view()),
    path("api/v1/assets/lookup", phase.AssetLookup.as_view()),
    path("api/v1/assets/<str:code>", phase.AssetDetail.as_view()),
    path("api/v1/assets/<str:code>/move", phase.AssetMove.as_view()),
    path("api/v1/device-models", phase.Models.as_view()),
    path("api/v1/device-models/<int:item_id>", phase.Models.as_view()),
    path("api/v1/stock-records", phase.Stock.as_view()),
    path("api/v1/stock-records/<int:item_id>/audit", phase.AuditStock.as_view()),
    path("api/v1/repairs", phase.Repairs.as_view()),
    path("api/v1/repairs/<str:code>", phase.Repairs.as_view()),
    path("api/v1/repair-vendors", phase.Vendors.as_view()),
    path("api/v1/open-close-records", phase.OpenClose.as_view()),
    path("api/v1/pending-tickets", phase.MailPool.as_view()),
    path("api/v1/pending-tickets/<int:item_id>", phase.MailDetail.as_view()),
    path("api/v1/pending-tickets/<int:item_id>/raw", phase.MailDetail.as_view(), {"download": True}),
    path("api/v1/pending-tickets/<int:item_id>/<str:action>", phase.MailReview.as_view()),
    path("api/v1/tickets/batch/template", phase.BulkTemplate.as_view()),
    path("api/v1/tickets/batch/preview", phase.BulkPreview.as_view()),
    path("api/v1/tickets/batch/<int:item_id>/commit", phase.BulkCommit.as_view()),
    path("api/v1/import/batches", phase.HistoryBatches.as_view()),
    path("api/v1/import/batches/<int:item_id>/<str:action>", phase.HistoryAction.as_view()),
    path("api/v1/reports/tickets", phase.Reports.as_view()),
    path("api/v1/config/<str:resource>", config.Config.as_view()),
    path("api/v1/config/<str:resource>/<int:item_id>", config.Config.as_view()),
    path("api/v1/customers", config.Customers.as_view()),
]

urlpatterns += [path("api/v1/prefs/tickets", phase.TicketPreferences.as_view())]

from . import accounts

urlpatterns += [
    path("api/v1/auth/forgot-password", accounts.PasswordReset.as_view()),
    path("api/v1/auth/reset-password", accounts.PasswordConfirm.as_view()),
    path("api/v1/auth/change-password", accounts.ChangePassword.as_view()),
]
