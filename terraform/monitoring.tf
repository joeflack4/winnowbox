# Error alerts: an email channel plus a log-based alert that fires on any ERROR from the winnowbox Cloud Run service.
# The address comes from the private tfvars (alert_email); with it empty, none of this is created.
# Error Reporting needs no setup beyond the API: it reads the tracebacks the app logs.
resource "google_project_service" "error_reporting" {
  service            = "clouderrorreporting.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "monitoring" {
  count              = var.alert_email == "" ? 0 : 1
  service            = "monitoring.googleapis.com"
  disable_on_destroy = false
}

resource "google_monitoring_notification_channel" "errors_email" {
  count        = var.alert_email == "" ? 0 : 1
  display_name = "Winnowbox error alerts (email)"
  type         = "email"
  labels       = { email_address = var.alert_email }
  depends_on   = [google_project_service.monitoring]
}

resource "google_monitoring_alert_policy" "errors" {
  count        = var.alert_email == "" ? 0 : 1
  display_name = "Winnowbox: error in logs"
  combiner     = "OR"
  conditions {
    display_name = "severity>=ERROR on the winnowbox service"
    condition_matched_log {
      filter = "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"winnowbox\" AND severity>=ERROR"
    }
  }
  alert_strategy {
    notification_rate_limit { period = "1800s" } # at most one email per 30 minutes
    auto_close = "86400s"
  }
  notification_channels = [google_monitoring_notification_channel.errors_email[0].id]
  depends_on            = [google_project_service.monitoring]
}
