"""Paginas HTML minimas do cliente. Todo valor dinamico passa por html.escape."""

from decimal import Decimal
from html import escape
from string import Template

from fastapi.responses import HTMLResponse

from billing_service.domain.budget import Budget, BudgetStatus

# O token vai na URL: nao pode vazar por Referer nem ficar em cache. Sem form-action no CSP de
# proposito: ele tambem bloquearia o redirect do formulario para o checkout.
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"
    ),
}

_LAYOUT = Template("""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>$title</title>
<style>
body { font: 16px/1.5 system-ui, sans-serif; color: #1c2430; background: #f3f5f8; margin: 0; }
main { max-width: 640px; margin: 32px auto; padding: 24px; background: #fff; border-radius: 8px; }
h1 { font-size: 24px; margin-top: 0; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 8px 4px; border-bottom: 1px solid #dde2ea; text-align: left; }
th:last-child, td:last-child { text-align: right; white-space: nowrap; }
form { display: inline-block; margin: 16px 8px 0 0; }
button { font: inherit; padding: 10px 20px; border: 1px solid #1f5fbf; border-radius: 6px;
  color: #1f5fbf; background: #fff; cursor: pointer; }
button.primary { color: #fff; background: #1f5fbf; }
</style>
</head>
<body><main><h1>$title</h1>$body</main></body>
</html>""")

_BUDGET = Template("""<p>Cliente: $customer<br>Situação: <strong>$status</strong></p>
<table>
<thead><tr><th>Item</th><th>Qtd.</th><th>Valor</th></tr></thead>
<tbody>$rows</tbody>
<tfoot><tr><th colspan="2">Total</th><th>$total</th></tr></tfoot>
</table>$actions""")


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    content = _LAYOUT.substitute(title=escape(title), body=body)
    return HTMLResponse(content, status_code=status, headers=_HEADERS)


def _brl(value: Decimal) -> str:
    return "R$ " + f"{value:,.2f}".translate(str.maketrans(",.", ".,"))


def _button(action: str, label: str, primary: bool = False) -> str:
    style = ' class="primary"' if primary else ""
    return (
        f'<form method="post" action="{escape(action)}">'
        f"<button{style}>{escape(label)}</button></form>"
    )


def message_page(title: str, message: str, status: int = 200) -> HTMLResponse:
    return _page(title, f"<p>{escape(message)}</p>", status)


def budget_page(budget: Budget, token: str) -> HTMLResponse:
    # Acoes relativas: funcionam atras de qualquer prefixo (ingress, API Gateway).
    actions = {
        BudgetStatus.AWAITING_APPROVAL: _button(f"{token}/approve", "Aprovar e pagar", True)
        + _button(f"{token}/reject", "Recusar"),
        BudgetStatus.AWAITING_PAYMENT: _button(
            f"{token}/approve", "Continuar para o pagamento", True
        ),
    }
    rows = "".join(
        f"<tr><td>{escape(line.name)}</td><td>{line.quantity}</td><td>{_brl(line.total)}</td></tr>"
        for line in budget.lines
    )
    body = _BUDGET.substitute(
        customer=escape(budget.customer_name),
        status=escape(budget.status.value),
        rows=rows,
        total=_brl(budget.total),
        actions=actions.get(budget.status, ""),
    )
    return _page(f"Orçamento da OS {budget.service_order_id}", body)


def simulator_page(budget: Budget) -> HTMLResponse:
    body = (
        f"<p>Pagamento de {_brl(budget.total)} (ambiente local, sem cobrança).</p>"
        + _button(f"{budget.id}/approved", "Aprovar pagamento", True)
        + _button(f"{budget.id}/refused", "Recusar pagamento")
    )
    return _page("Simulador de pagamento", body)
