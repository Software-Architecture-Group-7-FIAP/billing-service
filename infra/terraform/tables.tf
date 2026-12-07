# Single-table por ambiente. On-demand e sem PITR: custo zero parado (so storage).
# O mesmo esquema e criado por `python -m billing_service.bootstrap` no ambiente local.
resource "aws_dynamodb_table" "this" {
  for_each = toset(var.environments)

  name         = "${var.name}-${each.key}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }

  attribute {
    name = "GSI1PK"
    type = "S"
  }

  attribute {
    name = "GSI1SK"
    type = "S"
  }

  # Listagens de orcamentos por data de criacao.
  global_secondary_index {
    name            = "GSI1"
    projection_type = "ALL"

    key_schema {
      attribute_name = "GSI1PK"
      key_type       = "HASH"
    }

    key_schema {
      attribute_name = "GSI1SK"
      key_type       = "RANGE"
    }
  }

  # Criptografia em repouso padrao (chave da AWS, sem custo de KMS).
  deletion_protection_enabled = false
}
