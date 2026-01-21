from typing import List, Optional
from models import Stock, Quote
from repositories.stock_repository import StockRepository
import asyncio
from utils.chrome_driver import ChromeDriver


class StockDataService:
    """Service for handling stock data operations."""


    def __init__(self, stock_repository: StockRepository):
        self.stock_repository = stock_repository


    async def get_stock_with_quote(self, symbol: str) -> Optional[dict]:
        """Get stock information along with current quote."""
        stock = await self.stock_repository.get_stock_info(symbol)
        quote = await self.stock_repository.get_quote(symbol)

        if not stock or not quote:
            return None

        return {
            'stock': stock,
            'quote': quote
        }


    async def get_multiple_quotes(self, symbols: List[str]) -> List[Quote]:
        """Get quotes for multiple symbols."""
        return await self.stock_repository.get_multiple_quotes(symbols)


    async def get_fundamentus_stock_info(self, symbol: str) -> Optional[dict]:
        """Get stock information from Fundamentus for a single symbol."""        
        try:
            stock = await self.stock_repository.get_stock_info(symbol)
            return stock
        
        except Exception as e:
            print(f"Error retrieving stock info for {symbol}: {e}")
            return None


    async def get_fundamentus_quote(self, symbol: str) -> Optional[dict]:
        """Get quote information from Fundamentus for a single symbol."""
        try:
            quote = await self.stock_repository.get_quote(symbol)
            return quote
        
        except Exception as e:
            print(f"Error retrieving quote for {symbol}: {e}")
            return None


    async def get_fundamentus_data(self, symbols: List[str]) -> List[dict]:
        """Get comprehensive stock data from Fundamentus for multiple symbols."""
        results = []

        for symbol in symbols:
            stock = await self.get_fundamentus_stock_info(symbol)
            quote = await self.get_fundamentus_quote(symbol)

            if stock and quote:
                results.append({
                    'stock': stock,
                    'quote': quote
                })
            else:
                print(f"Could not retrieve data for {symbol}")

            await asyncio.sleep(1)

        return results