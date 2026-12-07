"""Cart views supporting both progressive HTML forms and JSON drawer updates."""

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from .services import add_to_cart, get_cart_summary, remove_cart_line, update_cart_line


def _serialize_summary(summary: dict) -> dict:
    return {
        "item_count": summary["item_count"],
        "subtotal_rupees": f"{summary['subtotal_rupees']:.2f}",
        "tax_rupees": f"{summary['tax_rupees']:.2f}",
        "total_rupees": f"{summary['total_rupees']:.2f}",
        "lines": [
            {
                "line_key": line["line_key"],
                "item_name": line["item_name"],
                "option_labels": line["option_labels"],
                "quantity": line["quantity"],
                "unit_rupees": f"{line['unit_rupees']:.2f}",
                "line_total_rupees": f"{line['line_total_rupees']:.2f}",
            }
            for line in summary["lines"]
        ],
    }


def _wants_json(request) -> bool:
    return request.headers.get("X-Requested-With") == "XMLHttpRequest" or "application/json" in request.headers.get(
        "Accept", ""
    )


@require_GET
def cart_detail_view(request):
    summary = get_cart_summary(request)
    if _wants_json(request):
        return JsonResponse(_serialize_summary(summary))
    return render(request, "cart/cart_detail.html", {"cart": summary})


@require_POST
def cart_add_view(request):
    try:
        item_id = int(request.POST.get("item_id", "0"))
        quantity = int(request.POST.get("quantity", "1"))
        raw_options = list(request.POST.getlist("options"))
        for key in request.POST:
            if key.startswith("group_"):
                raw_options.extend(request.POST.getlist(key))
        option_ids = [int(oid) for oid in raw_options if str(oid).isdigit()]
        summary = add_to_cart(request, item_id=item_id, option_ids=option_ids, quantity=quantity)
    except (ValueError, TypeError) as exc:
        if _wants_json(request):
            return JsonResponse({"error": str(exc)}, status=400)
        messages.error(request, str(exc))
        return redirect("menu:list")

    if _wants_json(request):
        return JsonResponse(_serialize_summary(summary))
    messages.success(request, "Added to your shopping bag.")
    return redirect("cart:detail")


@require_POST
def cart_update_view(request):
    line_key = (request.POST.get("line_key") or "").strip()[:32]
    try:
        quantity = int(request.POST.get("quantity", "1"))
        summary = update_cart_line(request, line_key=line_key, quantity=quantity)
    except (ValueError, TypeError) as exc:
        if _wants_json(request):
            return JsonResponse({"error": str(exc)}, status=400)
        messages.error(request, str(exc))
        return redirect("cart:detail")

    if _wants_json(request):
        return JsonResponse(_serialize_summary(summary))
    return redirect("cart:detail")


@require_POST
def cart_remove_view(request):
    line_key = (request.POST.get("line_key") or "").strip()[:32]
    summary = remove_cart_line(request, line_key=line_key)
    if _wants_json(request):
        return JsonResponse(_serialize_summary(summary))
    return redirect("cart:detail")
