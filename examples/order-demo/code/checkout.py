"""演示代码：故意保留金额单位错误，供只读分析使用。"""


def payable_cents(unit_price_cents: int, quantity: int, discount_cents: int) -> int:
    """计算应付金额；示例错误地将已经以分计价的优惠再次乘以 100。"""
    return unit_price_cents * quantity - discount_cents * 100
