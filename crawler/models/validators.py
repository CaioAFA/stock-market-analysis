from typing import Annotated
from pydantic import Field

# Define a reusable StockSymbol type
StockSymbolValidator = Annotated[str, Field(min_length=1, max_length=10, pattern=r"^[A-Z0-9]+$")]

PositivePriceValidator = Annotated[float, Field(ge=0)]
