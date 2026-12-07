# Fila de comandos da saga (enviados pelo os-service) e a DLQ. FIFO: ordem por OS.
# O topico de eventos e a fila de respostas sao do os-service.
resource "aws_sqs_queue" "dlq" {
  for_each = toset(var.environments)

  name                      = "${var.name}-${each.key}-dlq.fifo"
  fifo_queue                = true
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "commands" {
  for_each = toset(var.environments)

  name       = "${var.name}-${each.key}.fifo"
  fifo_queue = true
  # 14 dias: a plataforma passa a maior parte do tempo desligada.
  message_retention_seconds  = 1209600
  visibility_timeout_seconds = 60
  receive_wait_time_seconds  = 20
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq[each.key].arn
    maxReceiveCount     = 5
  })
}
