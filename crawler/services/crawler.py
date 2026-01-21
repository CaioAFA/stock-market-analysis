from typing import List
import sys
from repositories import FundamentusStockRepository

from services.stock_data_service import StockDataService
from utils.chrome_driver import ChromeDriver


async def crawl_fundamentus():
    """Crawl stock data from Fundamentus website."""

    symbols = sys.argv[1:] if len(sys.argv) > 1 else None

    if not symbols:
        symbols = ['BRAP3', 'CMIN3', 'VALE3']

    repository = FundamentusStockRepository(
        ChromeDriver(headless=False).get_driver()
    )

    service = StockDataService(
        stock_repository=repository
    )

    print(f"Crawling Fundamentus for symbols: {', '.join(symbols)}")
    print("-" * 50)

    for symb in symbols:
        stock = await service.get_fundamentus_stock_info(symb)
        quote = await service.get_fundamentus_quote(symb)

        print(f"\n{stock.symbol}:")
        print(f"  Company Name: {stock.name}")
        print(f"  Type: {stock.type}")
        print(f"  Segment: {stock.segment}")
        print(f"  Subsegment: {stock.subsegment}")
        print(f"  Current Price: R$ {quote.current_price:.2f}")
        if quote.change_percent is not None:
            print(f"  Change %: {quote.change_percent:.2f}%")
        if quote.high_52w is not None:
            print(f"  High: R$ {quote.high_52w:.2f}")
        if quote.low_52w is not None:
            print(f"  Low: R$ {quote.low_52w:.2f}")
