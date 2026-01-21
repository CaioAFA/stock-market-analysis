# Stock Market BigData Project

A BigData application for stock market analysis using Python and Clean Architecture principles.

## Overview

This project fetches stock market data from the Finnhub API, processes it using Apache Spark, and stores the results in a database for analysis and visualization.

## Architecture

Following Clean Architecture principles:

- **models/**: Domain entities (Stock, Quote)
- **repositories/**: Data access layer with abstract interfaces and implementations
- **services/**: Application services/use cases
- **utils/**: Utility functions and configuration

## Setup

1. Clone the repository
2. Create and activate a conda environment with Python 3.10:
   ```bash
   conda create -n stock-market-env python=3.10 -y
   conda activate stock-market-env
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Set up environment variables:
   ```bash
   export FINNHUB_API_KEY=your_api_key_here
   ```

   Get your API key from [Finnhub](https://finnhub.io/)

### Environment Management

- **Activate environment**: `conda activate stock-market-env`
- **Deactivate environment**: `conda deactivate`
- **Python version**: 3.10.19 (optimal for data science and async operations)
- **Dependencies**: aiohttp for API calls, python-dotenv for environment variable management

## Usage

Run the main script to fetch stock data:

```bash
python main.py AAPL GOOGL MSFT
```

Or run with default symbols:

```bash
python main.py
```

## Features

- Fetch real-time stock quotes
- Get company information
- Concurrent data fetching for multiple symbols
- Clean, modular architecture following SOLID principles

## Future Enhancements

- Apache Spark integration for big data processing
- Database storage (PostgreSQL/MongoDB)
- Data visualization dashboard
- Historical data analysis
- Real-time streaming data processing