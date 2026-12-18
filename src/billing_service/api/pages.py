"""Paginas HTML do cliente, no visual do front. Todo valor dinamico passa por html.escape."""

from decimal import Decimal
from html import escape
from string import Template

from fastapi.responses import HTMLResponse

from billing_service.domain.budget import Budget, BudgetLine, BudgetStatus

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

# Fonte do sistema: a pagina nao carrega nada de fora.
_LAYOUT = Template("""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>$title</title>
<style>
* { box-sizing: border-box; }
body { display: flex; flex-direction: column; min-height: 100vh; min-height: 100dvh; margin: 0;
  font: 500 17px/1.4 system-ui, sans-serif; color: #10211d; background: #fff; }
header { padding: 16px 0; background: #0b3b2e; }
header div, main { width: 100%; max-width: 560px; margin: 0 auto; padding: 0 24px; }
.plate { display: inline-block; border: 2px solid #10211d; border-top: 8px solid #1f3f9e;
  border-radius: 5px; padding: 1px 10px 2px; font-size: 20px; line-height: 1.2; font-weight: 700;
  letter-spacing: .06em; color: #10211d; background: #fff; }
main { display: flex; flex: 1; flex-direction: column; padding-top: 32px; padding-bottom: 32px; }
h1 { margin: 0; font-size: 32px; line-height: 1.12; font-weight: 650; text-wrap: balance;
  overflow-wrap: anywhere; }
p { margin: 10px 0 0; color: #4d5d58; text-wrap: pretty; }
ul { margin: 24px 0 0; padding: 0; list-style: none; font-variant-numeric: tabular-nums; }
li { display: flex; justify-content: space-between; gap: 16px; padding: 14px 0;
  border-top: 1px solid #d3dad7; overflow-wrap: anywhere; }
li span:last-child { white-space: nowrap; }
li.total { border-top: 2px solid #10211d; font-size: 20px; font-weight: 700; }
.actions { display: grid; gap: 10px; margin-top: auto; padding-top: 24px; }
.actions p { margin: 0; font-size: 14px; text-align: center; }
form { margin: 0; }
button, .button { display: flex; align-items: center; justify-content: center; width: 100%;
  min-height: 54px; border: 1.5px solid #74857f; border-radius: 6px; padding: 0 18px;
  font: inherit; font-weight: 600; text-decoration: none; color: #10211d; background: #fff;
  cursor: pointer; }
button:hover, .button:hover { border-color: #10211d; }
button.primary { border-color: #0f5c46; color: #fff; background: #0f5c46; }
button.primary:hover { border-color: #0b3b2e; background: #0b3b2e; }
:focus-visible { outline: 3px solid #1f3f9e; outline-offset: 2px; }
.paid { color: #fff; background: #0b3b2e; }
.paid h1 { margin-top: auto; font-size: 42px; }
.paid p { color: #d5e5de; }
.paid :focus-visible { outline-color: #f5c21b; }
@media (min-width: 640px) {
  main { flex: none; padding-top: 56px; }
  .paid main { flex: 1; }
}
</style>
</head>
<body class="$tone">
<header><div><span class="plate">OFICINA</span></div></header>
<main><h1>$title</h1><p>$note</p>$body</main>
</body>
</html>""")

_NEW_BUDGET = "Fale com a oficina para receber um novo orçamento."


def _page(
    title: str, note: str, body: str = "", status: int = 200, tone: str = "plain"
) -> HTMLResponse:
    content = _LAYOUT.substitute(title=escape(title), note=escape(note), body=body, tone=tone)
    return HTMLResponse(content, status_code=status, headers=_HEADERS)


def _brl(value: Decimal) -> str:
    return "R$ " + f"{value:,.2f}".translate(str.maketrans(",.", ".,"))


def _button(action: str, label: str, primary: bool = False) -> str:
    style = ' class="primary"' if primary else ""
    return (
        f'<form method="post" action="{escape(action)}">'
        f"<button{style}>{escape(label)}</button></form>"
    )


def _actions(*items: str) -> str:
    return f'<div class="actions">{"".join(items)}</div>'


def _line(line: BudgetLine) -> str:
    name = line.name if line.quantity == 1 else f"{line.quantity}x {line.name}"
    return f"<li><span>{escape(name)}</span><span>{_brl(line.total)}</span></li>"


def _lines(budget: Budget) -> str:
    total = f'<li class="total"><span>Total</span><span>{_brl(budget.total)}</span></li>'
    return f"<ul>{''.join(map(_line, budget.lines))}{total}</ul>"


def _heading(budget: Budget) -> tuple[str, str]:
    name, total = budget.customer_name.split()[0], _brl(budget.total)
    order = f"Orçamento da OS {budget.service_order_id}."
    return {
        BudgetStatus.AWAITING_APPROVAL: (
            f"{name}, o conserto fica em {total}",
            f"{order} O reparo só começa depois do pagamento.",
        ),
        BudgetStatus.AWAITING_PAYMENT: (
            f"{name}, falta pagar {total}",
            f"{order} O reparo só começa depois do pagamento.",
        ),
        BudgetStatus.REJECTED: ("Você recusou este orçamento", f"{order} {_NEW_BUDGET}"),
        BudgetStatus.PAYMENT_REFUSED: ("O pagamento não foi aprovado", f"{order} {_NEW_BUDGET}"),
        BudgetStatus.REFUNDED: (f"Devolvemos {total}", f"{order} {_NEW_BUDGET}"),
        BudgetStatus.CANCELLED: ("Este orçamento foi cancelado", f"{order} {_NEW_BUDGET}"),
    }[budget.status]


def message_page(title: str, message: str, status: int = 200) -> HTMLResponse:
    return _page(title, message, status=status)


def paid_page(note: str, site_url: str | None) -> HTMLResponse:
    link = (
        f'<a class="button" href="{escape(site_url)}/acompanhar">Acompanhar o reparo</a>'
        if site_url
        else ""
    )
    return _page("Pago. Agora é com a oficina.", note, _actions(link), tone="paid")


def budget_page(budget: Budget, token: str, site_url: str | None) -> HTMLResponse:
    if budget.status == BudgetStatus.PAID:
        note = f"Recebemos {_brl(budget.total)} pela OS {budget.service_order_id}."
        return paid_page(note, site_url)
    # Acoes relativas: funcionam atras de qualquer prefixo (ingress, API Gateway).
    provider = "<p>Pagamento pelo Mercado Pago.</p>"
    actions = {
        BudgetStatus.AWAITING_APPROVAL: _actions(
            _button(f"{token}/approve", "Aprovar e pagar", True),
            _button(f"{token}/reject", "Recusar orçamento"),
            provider,
        ),
        BudgetStatus.AWAITING_PAYMENT: _actions(
            _button(f"{token}/approve", "Continuar para o pagamento", True), provider
        ),
    }
    return _page(*_heading(budget), _lines(budget) + actions.get(budget.status, ""))


def simulator_page(budget: Budget) -> HTMLResponse:
    body = _actions(
        _button(f"{budget.id}/approved", "Aprovar pagamento", True),
        _button(f"{budget.id}/refused", "Recusar pagamento"),
    )
    note = f"Pagamento de {_brl(budget.total)} (ambiente local, sem cobrança)."
    return _page("Simulador de pagamento", note, body)
