import asyncio
from typing import List, Optional
from datetime import datetime
from selenium.webdriver.common.by import By

from models import Stock, Quote
from repositories.stock_repository import StockRepository
from utils.chrome_driver import ChromeDriver


class FundamentusStockRepository(StockRepository):
    """Fundamentus website implementation of StockRepository using Selenium."""

    def __init__(self, driver: ChromeDriver = None):
        self.__driver = driver
        self.__base_url = "https://www.fundamentus.com.br/detalhes.php"


    def _extract_price_info(self, driver) -> dict:
        """Extract price information from the page."""
        try:
            price_info = {}

            # Current price - look for the cotacao table
            try:
                # Find the table with cotacao
                cotacao_element = driver.find_element(By.XPATH, "/html/body/div[1]/div[2]/table[1]/tbody/tr[1]/td[4]/span")
                price_text = cotacao_element.text.replace('R$', '').replace(',', '.').strip()
                price_info['current_price'] = float(price_text)
            except:
                price_info['current_price'] = None

            # Change percentage - from Oscilações table
            try:
                dia_element = driver.find_element(By.XPATH, "/html/body/div[1]/div[2]/table[3]/tbody/tr[2]/td[2]/span/font")
                change_text = dia_element.text.replace('%', '').replace(',', '.').strip()
                if change_text:
                    price_info['change_percent'] = float(change_text) / 100
                else:
                    price_info['change_percent'] = None
            except:
                price_info['change_percent'] = None

            # High and Low from 52 week data
            try:
                min_element = driver.find_element(By.XPATH, "/html/body/div[1]/div[2]/table[1]/tbody/tr[3]/td[4]/span")
                price_info['low'] = float(min_element.text.replace(',', '.'))
            except:
                price_info['low'] = None

            try:
                max_element = driver.find_element(By.XPATH, "/html/body/div[1]/div[2]/table[1]/tbody/tr[4]/td[4]/span")
                price_info['high'] = float(max_element.text.replace(',', '.'))
            except:
                price_info['high'] = None

            return price_info

        except Exception as e:
            print(f"Error extracting price info: {e}")
            return {
                'current_price': None,
                'change_percent': None,
                'high': None,
                'low': None
            }


    def _extract_company_info(self, driver) -> dict:
        """Extract company information from the page."""
        try:
            company_info = {}

            # Company name
            try:
                empresa_element = driver.find_element(By.XPATH, "/html/body/div[1]/div[2]/table[1]/tbody/tr[3]/td[2]/span")
                company_info['name'] = empresa_element.text.strip()
            except:
                company_info['name'] = None

            # Company type
            try:
                tipo_element = driver.find_element(By.XPATH, "/html/body/div[1]/div[2]/table[1]/tbody/tr[2]/td[2]/span")
                company_info['type'] = tipo_element.text.strip()
            except:
                company_info['type'] = None

            # Segment
            try:
                setor_element = driver.find_element(By.XPATH, "/html/body/div[1]/div[2]/table[1]/tbody/tr[4]/td[2]/span/a")
                company_info['segment'] = setor_element.text.strip()
            except:
                company_info['segment'] = None

            # Subsegment
            try:
                subsetor_element = driver.find_element(By.XPATH, "/html/body/div[1]/div[2]/table[1]/tbody/tr[5]/td[2]/span/a")
                company_info['subsegment'] = subsetor_element.text.strip()
            except:
                company_info['subsegment'] = None

            return company_info

        except Exception as e:
            raise Exception(f"Error extracting company info: {e}")


    async def get_stock_info(self, symbol: str) -> Optional[Stock]:
        """Get basic stock information by symbol from Fundamentus."""
        try:
            self.go_to_symbol_url(symbol)

            company_info = self._extract_company_info(self.__driver)

            return Stock(
                symbol=symbol.upper(),
                name=company_info.get('name'),
                type=company_info.get('type'),
                segment=company_info.get('segment'),
                subsegment=company_info.get('subsegment'),
                currency="BRL",  # Brazilian Real
                exchange="B3"  # Brazilian Stock Exchange
            )

        except Exception as e:
            print(f"Error getting stock info for {symbol}: {e}")
            return None


    async def get_quote(self, symbol: str) -> Optional[Quote]:
        """Get current quote for a stock symbol from Fundamentus."""
        try:
            self.go_to_symbol_url(symbol)

            price_info = self._extract_price_info(self.__driver)

            # Calculate change if we have current price and change percent
            change = None
            if price_info.get('current_price') and price_info.get('change_percent'):
                change = price_info['current_price'] * (price_info['change_percent'] / 100)

            return Quote(
                symbol=symbol.upper(),
                current_price=price_info.get('current_price'),
                change=change,
                change_percent=price_info.get('change_percent'),
                high_52w=price_info.get('high'),
                low_52w=price_info.get('low'),
                timestamp=datetime.now()
            )
        
        except Exception as e:
            print(f"Error getting quote for {symbol}: {e}")
            return None


    async def get_multiple_quotes(self, symbols: List[str]) -> List[Quote]:
        """Get quotes for multiple symbols concurrently."""
        quotes = []

        for symbol in symbols:
            quote = await self.get_quote(symbol)
            if quote:
                quotes.append(quote)

            # Add small delay to be respectful to the website
            await asyncio.sleep(1)

        return quotes


    def go_to_symbol_url(self, symbol: str):
        url = f"{self.__base_url}?papel={symbol}"
        if self.__driver.current_url != url:
            self.__driver.get(url)