from selenium.webdriver.chrome.options import Options
from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service


_DRIVER = None


class ChromeDriver(object):
    def __init__(self, headless: bool = True):
        """Setup Chrome driver."""
        global _DRIVER

        self.__driver = _DRIVER

        if self.__driver is None:
            chrome_options = Options()

            if headless:
                chrome_options.add_argument("--headless")
            
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--disable-gpu")
            chrome_options.add_argument("--window-size=1920,1080")

            service = Service()
            self.__driver = webdriver.Chrome(service=service, options=chrome_options)


    def _close_driver(self):
        """Close the driver if it's open."""
        if self.__driver:
            self.__driver.quit()
            self.__driver = None


    def get_driver(self):
        """Get the Chrome driver instance."""
        return self.__driver