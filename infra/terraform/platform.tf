# Contrato publicado pelo k8s-infra (sem ler o state de outro repo).
# DynamoDB e acessado pelo endpoint publico da AWS: so a role da EC2 e necessaria.
data "aws_ssm_parameter" "node_role_name" {
  name = "/auto-shop/platform/node-role-name"
}

data "aws_caller_identity" "current" {}
