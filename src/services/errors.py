"""Falhas que determinam a disposição de uma entrega."""


class RetryableReceiptError(RuntimeError):
    """O SQS pode entregar o evento novamente."""


class InvalidReceiptError(RuntimeError):
    """O recibo não pode ser processado com os dados enviados."""


class ReceiptNeedsReview(RuntimeError):
    """Uma operação precisa de reconciliação antes de prosseguir."""
