from pydantic import BaseModel, Field, AfterValidator
from typing import Optional, Annotated
from datetime import datetime
from models.validators import StockSymbolValidator, PositivePriceValidator


class Stock(BaseModel):
    """Domain model for a stock."""
    symbol: StockSymbolValidator
    name: Optional[str] = None
    type: Optional[str] = None
    currency: Optional[str] = None
    exchange: Optional[str] = None
    segment: Optional[str] = None
    subsegment: Optional[str] = None



class Quote(BaseModel):
    """Domain model for a stock quote."""
    symbol: str
    current_price: float
    change: Optional[float] = None
    change_percent: Optional[float] = None
    high_52w: Optional[float] = float
    low_52w: Optional[float] = float
    timestamp: Optional[datetime] = datetime.now()
