# Segredos no SSM (SecureString, gratis). Os pods leem pela role da EC2 (IMDS).
locals {
  prefix = "/auto-shop/billing-service"
}

resource "random_password" "internal_token" {
  for_each = toset(var.environments)

  length  = 40
  special = false
}

resource "aws_ssm_parameter" "internal_token" {
  for_each = random_password.internal_token

  name  = "${local.prefix}/${each.key}/internal-token"
  type  = "SecureString"
  value = each.value.result
}

resource "aws_ssm_parameter" "table_name" {
  for_each = aws_dynamodb_table.this

  name  = "${local.prefix}/${each.key}/table-name"
  type  = "String"
  value = each.value.name
}

# Access Token do Mercado Pago (credencial de teste em hml). O Terraform so cria o parametro com um
# placeholder write-only; o valor real e gravado pelo console e nao entra no state.
# Enquanto for o placeholder, a app responde que a credencial nao foi configurada.
resource "aws_ssm_parameter" "mp_access_token" {
  for_each = toset(var.environments)

  name             = "${local.prefix}/${each.key}/mp-access-token"
  type             = "SecureString"
  value_wo         = "PLACEHOLDER"
  value_wo_version = 1
}
