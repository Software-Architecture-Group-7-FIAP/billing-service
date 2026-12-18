output "table_names" {
  description = "Tabela DynamoDB por ambiente (tambem em /auto-shop/billing-service/<env>/table-name)."
  value       = { for env, table in aws_dynamodb_table.this : env => table.name }
}
