from abc import ABC, abstractmethod
from typing import List, Optional
from models import Stock, Quote


class StockRepository(ABC):
    """Abstract repository for stock data operations."""

    @abstractmethod
    async def get_stock_info(self, symbol: str) -> Optional[Stock]:
        """Get basic stock information by symbol."""
        pass

    @abstractmethod
    async def get_quote(self, symbol: str) -> Optional[Quote]:
        """Get current quote for a stock symbol."""
        pass

    @abstractmethod
    async def get_multiple_quotes(self, symbols: List[str]) -> List[Quote]:
        """Get quotes for multiple symbols."""
        pass