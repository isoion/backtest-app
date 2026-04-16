import pandas as pd
import json
import os
from datetime import datetime

# 주요 ETF 리스트 (시장 지수, 섹터, 테마 등 약 100여 개)
MAJOR_ETFS = [
    # 시장 지수 ETF
    "SPY", "QQQ", "DIA", "IWM", "IWF", "IWD", "VTI", "VOO", "VT",
    # 섹터 ETF
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLC", "XLY", "XLP", "XLB", "XLU", "XLRE",
    # 테마/전략 ETF
    "ARKK", "ARKW", "ARKG", "ARKF",
    "SOXX", "SMH", "SOXL", "SOXS",
    "TQQQ", "SQQQ", "QLD", "PSQ",
    "SPXL", "SPXS", "UPRO", "SH",
    # 채권 ETF
    "TLT", "SHY", "IEF", "AGG", "BND", "LQD", "HYG", "TIP", "BNDX",
    # 배당 ETF
    "SCHD", "VYM", "HDV", "DVY", "SPHD", "JEPI", "JEPQ",
    # 국제 ETF
    "EEM", "VWO", "EFA", "VEA", "IEFA", "INDA", "FXI", "EWJ", "EWZ",
    # 원자재/실물
    "GLD", "SLV", "IAU", "GDX", "GDXJ", "USO", "OIH", "XOP",
    # 부동산
    "VNQ", "VNQI", "IYR",
    # 성장/가치
    "VUG", "VTV", "VOOG", "VOOV", "MGK", "RPV",
    # 기타 인기 ETF
    "KWEB", "MCHI", "XBI", "IBB", "HACK", "BOTZ", "ROBO", "ICLN", "TAN", "QCLN", "JETS", "PBW",
    # 배당 성장
    "DGRW", "VIG", "DGRO", "NOBL",
    # 단기 자금
    "SGOV", "BIL", "SHV",
    # 크립토 관련
    "BITO", "IBIT", "GBTC", "COIN"
]

def build_ticker_list():
    print("Scraping S&P 500 tickers from Wikipedia...")
    try:
        import requests
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
        response = requests.get(url, headers=headers)
        tables = pd.read_html(response.text)
        sp500_df = tables[0]
        sp500_tickers = sp500_df['Symbol'].tolist()
        
        # Yahoo Finance에서는 BRK.B를 BRK-B로 사용함
        sp500_tickers = [t.replace('.', '-') for t in sp500_tickers]
        print(f"Successfully scraped {len(sp500_tickers)} S&P 500 tickers.")
    except Exception as e:
        print(f"Failed to scrape S&P 500: {e}")
        sp500_tickers = []
        
    all_tickers = sorted(list(set(sp500_tickers + MAJOR_ETFS)))
    
    data = {
        "generated_at": datetime.now().strftime("%Y-%m-%d"),
        "total_count": len(all_tickers),
        "sp500": sp500_tickers,
        "etfs": MAJOR_ETFS,
        "all_tickers": all_tickers
    }
    
    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_path = os.path.join(script_dir, "ticker_list.json")
    
    with open(output_path, "w") as f:
        json.dump(data, f, indent=4)
        
    print(f"Saved {len(all_tickers)} unique tickers to {output_path}")

if __name__ == "__main__":
    build_ticker_list()
