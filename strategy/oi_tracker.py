import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml
from logger import logger
import pandas as pd
import time
from datetime import datetime, timedelta

class OITrackerStrategy:
    def __init__(self, broker, config, order_manager):
        for k, v in config.items():
            setattr(self, f'strat_var_{k}', v)
        self.broker = broker
        self.order_manager = order_manager
        self.broker.download_instruments()
        self.instruments = self.broker.instruments_df
        self.nifty_symbol = "NSE:NIFTY 50"
        self.nifty_instrument_token = self.broker.get_quote(self.nifty_symbol)[self.nifty_symbol]['instrument_token']
        self.oi_data = {}
        self._initialize_state()

    def _initialize_state(self):
        self.last_update_time = time.time()
        self.nifty_data = {}

    def on_ticks_update(self, ticks):
        current_time = time.time()
        if current_time - self.last_update_time >= 60:
            self.last_update_time = current_time
            self.update_oi_data()

    def update_oi_data(self):
        # 1. Get current NIFTY price and determine strike prices
        nifty_price = self._get_nifty_price()
        atm_strike = self._get_atm_strike(nifty_price)
        strike_prices = self._get_strike_prices(atm_strike)

        # 2. Fetch historical OI data
        self._fetch_oi_data(strike_prices)

        # 3. Calculate OI changes
        self._calculate_oi_changes()
        self._calculate_nifty_changes()

        # 4. Display tables
        self._display_tables()

    def _get_nifty_price(self):
        return self.broker.get_quote(self.nifty_symbol)[self.nifty_symbol]['last_price']

    def _get_atm_strike(self, price):
        return round(price / 50) * 50

    def _get_strike_prices(self, atm_strike):
        return [atm_strike + i * 50 for i in range(-2, 3)]

    def _fetch_oi_data(self, strike_prices):
        today = datetime.now()
        from_date = today - timedelta(hours=3)
        to_date = today

        for strike in strike_prices:
            for option_type in ["CE", "PE"]:
                instrument = self._find_option_instrument(strike, option_type)
                if instrument is not None:
                    instrument_token = instrument['instrument_token']
                    historical_data = self.broker.get_historical_data(
                        instrument_token, from_date, to_date, "minute", oi=True
                    )
                    self.oi_data[(strike, option_type)] = historical_data

    def _find_option_instrument(self, strike, option_type):
        nifty_options = self.instruments[
            (self.instruments['name'] == 'NIFTY') &
            (self.instruments['instrument_type'] == option_type) &
            (self.instruments['strike'] == strike)
        ]
        if not nifty_options.empty:
            return nifty_options.sort_values(by='expiry').iloc[0]
        return None

    def _get_oi_at_time(self, strike, option_type, target_time):
        if (strike, option_type) in self.oi_data:
            data = self.oi_data[(strike, option_type)]
            for record in reversed(data):
                if record['date'] <= target_time:
                    return record['oi']
        return None

    def _calculate_oi_changes(self):
        self.oi_change_data = {}
        now = datetime.now()
        time_intervals = [3, 5, 10, 15, 30, 180]

        for strike, option_type in self.oi_data.keys():
            current_oi = self._get_oi_at_time(strike, option_type, now)
            if current_oi is None:
                continue

            self.oi_change_data[(strike, option_type)] = {}
            for interval in time_intervals:
                past_time = now - timedelta(minutes=interval)
                past_oi = self._get_oi_at_time(strike, option_type, past_time)

                if past_oi is not None and past_oi != 0:
                    abs_change = current_oi - past_oi
                    pct_change = (abs_change / past_oi) * 100
                    self.oi_change_data[(strike, option_type)][interval] = (pct_change, abs_change)
                else:
                    self.oi_change_data[(strike, option_type)][interval] = (0, 0)

    def _calculate_nifty_changes(self):
        self.nifty_change_data = {}
        now = datetime.now()
        current_price = self._get_nifty_price()
        time_intervals = [3, 5, 10, 15, 30, 180]

        for interval in time_intervals:
            past_time = now - timedelta(minutes=interval)
            # This is a simplification. In a real scenario, you'd need to fetch historical NIFTY data.
            # For this example, I'm assuming the broker can provide historical NIFTY prices.
            # If not, you'd need to store NIFTY prices over time.
            # To avoid complexity, I will use a placeholder for past NIFTY prices.
            past_price = self._get_nifty_price_at_time(past_time)

            if past_price is not None:
                abs_change = current_price - past_price
                pct_change = (abs_change / past_price) * 100
                self.nifty_change_data[interval] = (pct_change, abs_change)
            else:
                self.nifty_change_data[interval] = (0, 0)

    def _get_nifty_price_at_time(self, target_time):
        from_date = target_time - timedelta(minutes=1)
        to_date = target_time

        historical_data = self.broker.get_historical_data(
            self.nifty_instrument_token, from_date, to_date, "minute"
        )

        if historical_data and len(historical_data) > 0:
            return historical_data[-1]['close']
        return None


    def _display_tables(self):
        self._display_oi_table("PUT", "PE")
        self._display_oi_table("CALL", "CE")
        self._display_nifty_table()

    def _display_oi_table(self, title, option_type):
        from rich.console import Console
        from rich.table import Table

        table = Table(title=f"{title} Options OI Change")
        table.add_column("Strike")
        table.add_column("Current OI")
        table.add_column("3 min")
        table.add_column("5 min")
        table.add_column("10 min")
        table.add_column("15 min")
        table.add_column("30 min")
        table.add_column("3 hr")

        atm_strike = self._get_atm_strike(self._get_nifty_price())
        strike_prices = self._get_strike_prices(atm_strike)

        red_cell_count = 0
        total_cells = 0

        for strike in strike_prices:
            now = datetime.now()
            current_oi = self._get_oi_at_time(strike, option_type, now)
            if current_oi is None:
                continue

            row = [str(strike), f"{current_oi:,}"]
            for interval in [3, 5, 10, 15, 30, 180]:
                total_cells += 1
                if (strike, option_type) in self.oi_change_data and interval in self.oi_change_data[(strike, option_type)]:
                    pct_change, abs_change = self.oi_change_data[(strike, option_type)][interval]
                    cell_str = f"{pct_change:.2f}% ({abs_change:,})"
                    if self._is_cell_colored(interval, pct_change):
                        red_cell_count += 1
                        row.append(f"[red]{cell_str}[/red]")
                    else:
                        row.append(cell_str)
                else:
                    row.append("-")
            table.add_row(*row)

        console = Console()
        console.print(table)

        if total_cells > 0 and (red_cell_count / total_cells) > 0.3:
            self._play_alert()

    def _display_nifty_table(self):
        from rich.console import Console
        from rich.table import Table

        table = Table(title="NIFTY Value Change")
        table.add_column("Current Price")
        table.add_column("3 min")
        table.add_column("5 min")
        table.add_column("10 min")
        table.add_column("15 min")
        table.add_column("30 min")
        table.add_column("3 hr")

        current_price = self._get_nifty_price()
        row = [f"{current_price:,.2f}"]
        for interval in [3, 5, 10, 15, 30, 180]:
            if interval in self.nifty_change_data:
                pct_change, abs_change = self.nifty_change_data[interval]
                row.append(f"{pct_change:.2f}% ({abs_change:,.2f})")
            else:
                row.append("-")
        table.add_row(*row)

        console = Console()
        console.print(table)

    def _is_cell_colored(self, interval, pct_change):
        thresholds = {
            3: 10,
            5: 12,
            10: 15,
            15: 30,
            30: 30,
            180: 100,
        }
        return abs(pct_change) > thresholds.get(interval, 0)

    def _check_alerts(self):
        pass

    def _play_alert(self):
        import beepy
        beepy.beep(sound="alert")

if __name__ == "__main__":
    import time
    import yaml
    import sys
    import argparse
    from dispatcher import DataDispatcher
    from orders import OrderTracker
    from brokers.zerodha import ZerodhaBroker
    from logger import logger
    from queue import Queue
    import random
    import traceback
    import warnings
    warnings.filterwarnings("ignore")

    import logging
    logger.setLevel(logging.INFO)

    config_file = os.path.join(os.path.dirname(__file__), "configs/oi_tracker.yml")
    with open(config_file, 'r') as f:
        config = yaml.safe_load(f)['default']

    parser = argparse.ArgumentParser(description="OI Tracker")
    args = parser.parse_args()

    if os.getenv("BROKER_TOTP_ENABLE") == "true":
        logger.info("Using TOTP login flow")
        broker = ZerodhaBroker(without_totp=False)
    else:
        logger.info("Using normal login flow")
        broker = ZerodhaBroker(without_totp=True)

    order_tracker = OrderTracker()

    strategy = OITrackerStrategy(broker, config, order_tracker)

    try:
        while True:
            strategy.update_oi_data()
            time.sleep(config.get('update_interval', 60))
    except KeyboardInterrupt:
        logger.info("SHUTDOWN REQUESTED - Stopping strategy...")
    except Exception as e:
        logger.error(f"FATAL ERROR in main trading loop: {e}")
        traceback.print_exc()
    finally:
        logger.info("STRATEGY SHUTDOWN COMPLETE")
