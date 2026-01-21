import asyncio
import sys


from services.crawler import crawl_fundamentus

if __name__ == "__main__":
    # Allow passing symbols as command line arguments
    asyncio.run(crawl_fundamentus())