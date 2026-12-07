from .services import get_cart_summary


def cart_summary(request):
    return {"CART": get_cart_summary(request)}
