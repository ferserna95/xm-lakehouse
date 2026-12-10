variable "project" {
  description = "Prefijo para nombrar los recursos"
  type        = string
  default     = "xm-lakehouse"
}

variable "environment" {
  description = "Nombre del ambiente (dev, prod...)"
  type        = string
  default     = "dev"
}

variable "region" {
  description = "Región de AWS"
  type        = string
  default     = "us-east-1"
}

variable "lookback_days" {
  description = "Días hacia atrás que la ingesta diaria vuelve a descargar (absorbe reliquidaciones de XM)"
  type        = number
  default     = 7
}

variable "schedule_cron" {
  description = "Expresión cron de EventBridge Scheduler (hora de Colombia)"
  type        = string
  default     = "cron(15 7 * * ? *)"
}

variable "schedule_enabled" {
  description = "Activar la ejecución diaria automática"
  type        = bool
  default     = false # en pausa desde el 10 de diciembre de 2026
}

variable "glue_worker_type" {
  type    = string
  default = "G.1X"
}

variable "glue_number_of_workers" {
  type    = number
  default = 2
}

variable "alert_email" {
  description = "Correo para alertas de fallo y presupuesto. Vacío = sin suscripción"
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  description = "Presupuesto mensual en USD para la alerta de costos (0 = no crear)"
  type        = number
  default     = 10
}
