variable "region" {
  description = "Regiao AWS."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Prefixo dos recursos do servico."
  type        = string
  default     = "auto-shop-billing"
}

variable "environments" {
  description = "Ambientes; cada um tem a propria tabela e os proprios segredos."
  type        = list(string)
  default     = ["hml", "prod"]
}
