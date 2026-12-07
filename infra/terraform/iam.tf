# Os pods do k3s usam a role da EC2. O servico anexa so o que precisa.
# (Isolamento de IAM por servico no k3s esta no backlog.)
locals {
  ssm_arn = "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter"
}

data "aws_iam_policy_document" "billing_service" {
  statement {
    sid = "OwnTables"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
    ]
    resources = flatten([
      for table in aws_dynamodb_table.this : [table.arn, "${table.arn}/index/*"]
    ])
  }

  statement {
    sid       = "OwnParameters"
    actions   = ["ssm:GetParameter", "ssm:GetParameters"]
    resources = ["${local.ssm_arn}${local.prefix}/*"]
  }

  # Valida o JWT do admin emitido pelo os-service (o API Gateway tambem valida na 5.6).
  statement {
    sid     = "OsServiceJwtSecret"
    actions = ["ssm:GetParameter"]
    resources = [
      for env in var.environments : "${local.ssm_arn}/auto-shop/os-service/${env}/jwt-secret"
    ]
  }

  # Base dos links publicos (aprovacao do orcamento, retorno e webhook do Mercado Pago).
  statement {
    sid       = "GatewayUrl"
    actions   = ["ssm:GetParameter"]
    resources = ["${local.ssm_arn}/auto-shop/platform/gateway-url"]
  }

  # Saga: consome os proprios comandos e publica no topico do os-service.
  statement {
    sid       = "OwnQueue"
    actions   = ["sqs:GetQueueUrl", "sqs:ReceiveMessage", "sqs:DeleteMessage"]
    resources = [for queue in aws_sqs_queue.commands : queue.arn]
  }

  statement {
    sid     = "PublishEvents"
    actions = ["sns:Publish"]
    resources = [
      for env in var.environments :
      "arn:aws:sns:${var.region}:${data.aws_caller_identity.current.account_id}:auto-shop-events-${env}.fifo"
    ]
  }

  statement {
    sid     = "EventsTopicArn"
    actions = ["ssm:GetParameter"]
    resources = [
      for env in var.environments : "${local.ssm_arn}/auto-shop/os-service/${env}/events-topic-arn"
    ]
  }
}

resource "aws_iam_role_policy" "billing_service" {
  name   = "billing-service"
  role   = data.aws_ssm_parameter.node_role_name.value
  policy = data.aws_iam_policy_document.billing_service.json
}
