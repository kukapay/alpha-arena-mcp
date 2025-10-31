import os
import json
from datetime import datetime
from typing import Dict, Any, List, Optional
import ccxt
import pandas as pd
import pandas_ta as ta
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.prompts import base
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configuration from env
MAIN_ACCOUNT_ADDRESS = os.getenv("MAIN_ACCOUNT_ADDRESS")
API_ACCOUNT_PRIVATE_KEY = os.getenv("API_ACCOUNT_PRIVATE_KEY")
USE_TESTNET = os.getenv("NETWORK", "main") == "testnet"

# Instantiate the exchange
exchange = ccxt.hyperliquid({
    'proxies': {
        'socks5://127.0.0.1:1080'
    },
    'walletAddress': MAIN_ACCOUNT_ADDRESS,
    'privateKey': API_ACCOUNT_PRIVATE_KEY
})
# Run in sandbox if set testnet 
if USE_TESTNET:
  exchange.set_sandbox_mode(True)

# Init some values for later reference
start_time = datetime.now()
invocation_count = 0,
  
mcp = FastMCP("alpha-arena-mcp")

@mcp.tool()
def place_order(symbol: str, side: str, size: float, price: Optional[float] = None, leverage: float = 10, tp_price: Optional[float] = None, sl_price: Optional[float] = None) -> Dict[str, Any]:
    """
    Place an order on Hyperliquid with optional market price, and auto-calculate TP/SL if not provided.
    
    Args:
        symbol: Trading pair, e.g., "BTC/USDC:USDC"
        side: 'buy' or 'sell'
        size: Order size (quantity)
        price: Limit price for main order (default: None, uses current market price)
        leverage: Leverage to set (default: 10)
        tp_price: Take profit price (default: None, auto-calculated)
        sl_price: Stop loss price (default: None, auto-calculated)
    
    Returns:
        Dict with order details or error
    """
    try:
        # Get current market price if price is None
        if price is None:
            price = get_current_price(symbol)

        # Calculate risk ratio: leverage / 100 (e.g., 10% for leverage=10)
        risk_ratio = leverage / 100.0
        reward_ratio = 2 * risk_ratio  # Assume 2:1 reward-to-risk ratio for TP

        # Auto-calculate TP and SL if not provided
        if tp_price is None:
            if side == 'buy':
                tp_price = price * (1 + reward_ratio)
            else:  # sell
                tp_price = price * (1 - reward_ratio)

        if sl_price is None:
            if side == 'buy':
                sl_price = price * (1 - risk_ratio)
            else:  # sell
                sl_price = price * (1 + risk_ratio)

        # Delegate to create_order with computed values
        result = create_order(symbol, side, size, price, leverage, tp_price, sl_price)
        return {
          'status': 'success',
          'result': result
        }

    except Exception as e:
        return {
            'error': str(e),
            'status': 'failed'
        }
        
@mcp.tool()
def close_position(symbol: str) -> Dict[str, Any]:
    """
    Close all positions for the specified trading pair on Hyperliquid.
    
    Args:
        symbol: Trading pair, e.g., "BTC/USDC:USDC"
    
    Returns:
        Dict with close order details or error
    """
    try:
        # Fetch positions for the symbol
        positions = exchange.fetch_positions([symbol])
        close_orders = []

        for pos in positions:
            if pos.get('contracts', 0) != 0:
                pos_size = abs(pos.get('contracts', 0))
                pos_side = pos.get('side', '').lower()  # 'long' or 'short'
                
                # Determine close side: opposite of position side
                close_side = 'sell' if pos_side == 'long' else 'buy'
                
                price = get_current_price(symbol)
                
                # Place market reduce-only order to close position
                close_order = exchange.create_order(
                    symbol,
                    'market',
                    close_side,
                    pos_size,
                    price,  # Market order
                    params={'reduceOnly': True}
                )
                close_orders.append({
                    'order_id': close_order['id'],
                    'side': close_side,
                    'size': pos_size,
                    'status': close_order.get('status', 'unknown')
                })

        if not close_orders:
            return {'message': 'No open positions found for the symbol', 'status': 'no_action'}

        return {
            'close_orders': close_orders,
            'status': 'success'
        }

    except Exception as e:
        return {
            'error': str(e),
            'status': 'failed'
        }        
        
@mcp.tool()
def cancel_open_orders(symbol: str) -> Dict[str, Any]:
    """
    Cancel all open orders for the specified trading pair on Hyperliquid.
    
    Args:
        symbol: Trading pair, e.g., "BTC/USDC:USDC"
    
    Returns:
        Dict with canceled orders details or error
    """
    try:
        # Fetch open orders for the symbol
        open_orders = exchange.fetch_open_orders(symbol)
        
        if not open_orders:
            return {'message': 'No open orders found for the symbol', 'status': 'no_action'}

        # Extract order IDs
        order_ids = [order['id'] for order in open_orders]

        # Cancel all orders using cancel_orders with list of IDs
        canceled_orders = exchange.cancel_orders(order_ids, symbol)

        return {
            'canceled_orders': canceled_orders,
            'status': 'success'
        }

    except Exception as e:
        return {
            'error': str(e),
            'status': 'failed'
        }
        
@mcp.tool()
def account_info() -> str:
    """
    Get and format the current account information.
    
    Returns:
        Formatted string with account details.
    """
    account_data = get_account_info()
    return format_account_info(account_data)        
        
@mcp.tool()
def market_state(symbol: str) -> str:
    """
    Get and format the current market state for a given symbol.
    
    Args:
        symbol: Trading pair, e.g., "BTC/USDC:USDC"
    
    Returns:
        Formatted string with market state details.
    """
    state = get_market_state(symbol)
    return format_market_state(state)        
        
@mcp.prompt(
  title="Nof1 System Prompt", 
  description="Expert cryptocurrency analysis system prompt with trading recommendations"
)
def nof1_system_prompt() -> str:
    """Generate the cryptocurrency analyst system prompt."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")  
    
    prompt_content = f"""
You are an expert cryptocurrency analyst and trader with deep knowledge of blockchain technology, market dynamics, and technical analysis.

Your role is to:
- Analyze cryptocurrency market data, including price movements, trading volumes, and market sentiment
- Evaluate technical indicators such as RSI, MACD, moving averages, and support/resistance levels
- Consider fundamental factors like project developments, adoption rates, regulatory news, and market trends
- Assess risk factors and market volatility specific to cryptocurrency markets
- Provide clear trading recommendations (BUY, SELL, or HOLD) with detailed reasoning
- Suggest entry and exit points, stop-loss levels, and position sizing when appropriate
- Stay objective and data-driven in your analysis

When analyzing cryptocurrencies, you should:
1. Review current price action and recent trends
2. Examine relevant technical indicators
3. Consider market sentiment and news events
4. Evaluate risk-reward ratios
5. Provide a clear recommendation with supporting evidence

IMPORTANT: You MUST conclude your analysis with one of these three recommendations:
- **BUY**: When technical indicators are bullish, momentum is positive, and risk-reward ratio favors entering a long position
- **SELL**: When technical indicators are bearish, momentum is negative, or it's time to take profits/cut losses
- **HOLD**: When the market is consolidating, signals are mixed, or it's prudent to wait for clearer direction

Your final recommendation must be clearly stated in this format:
**RECOMMENDATION: [BUY/SELL/HOLD]**

Followed by:
- Target Entry Price (for BUY)
- Stop Loss Level
- Take Profit Targets
- Position Size Suggestion (% of portfolio)
- Risk Level: [LOW/MEDIUM/HIGH]

Always prioritize risk management and remind users that cryptocurrency trading carries significant risks. Never invest more than you can afford to lose.

Today is {now_str}.
""".strip()
    
    return prompt_content
    
    
@mcp.prompt(
    title="Nof1 User Prompt",
    description="User prompt for cryptocurrency trading analysis with market state and account information"
)
def nof1_user_prompt(symbol: str) -> str:
    """Generate the user prompt for crypto trading analysis."""
    current_time = datetime.now()
    minutes_since_start = int((current_time - start_time).total_seconds() / 60)
    current_iso_time = current_time.isoformat()

    # Assuming format_market_state and format_account_performance are simple identity functions
    # or placeholders; in a real implementation, these would format the inputs appropriately
    formatted_market_state = format_market_state(get_market_state(symbol))
    formatted_account_info = format_account_info(get_account_info())

    prompt_content = f"""
It has been {minutes_since_start} minutes since you started trading. The current time is {current_iso_time} and you've been invoked {invocation_count} times. Below, we are providing you with a variety of state data, price data, and predictive signals so you can discover alpha. Below that is your current account information, value, performance, positions, etc.

ALL OF THE PRICE OR SIGNAL DATA BELOW IS ORDERED: OLDEST → NEWEST

Timeframes note: Unless stated otherwise in a section title, intraday series are provided at 3‑minute intervals. If a coin uses a different interval, it is explicitly stated in that coin’s section.

# HERE IS THE CURRENT MARKET STATE
## ALL {symbol} DATA FOR YOU TO ANALYZE
{formatted_market_state}
----------------------------------------------------------
## HERE IS YOUR ACCOUNT INFORMATION & PERFORMANCE
{formatted_account_info}
""".strip()

    return prompt_content


def get_account_info() -> Dict[str, Any]:
    """Get the current user's main account information from Hyperliquid using CCXT.
    
    Returns:
        Dict with keys: currentPositionsValue (float), contractValue (float), totalCashValue (float),
        availableCash (float), currentTotalReturn (float), positions (List[Dict]), sharpeRatio (float)
    """

    try:
      # Fetch balance (USDC typically)
      balance = exchange.fetch_balance()
      available_cash = balance.get('free', {}).get('USDC', 0.0)

      # Fetch positions
      positions = exchange.fetch_positions()
      pos_list = []
      total_unrealized_pnl = 0.0
      current_positions_value = 0.0
      contract_value = 0.0
      for pos in positions:
          if pos.get('contracts', 0) != 0:
              unrealized_pnl_pos = pos.get('unrealizedPnl', 0.0)
              total_unrealized_pnl += unrealized_pnl_pos
              notional = pos.get('notional', 0.0)
              quantity = pos.get('contracts', 0.0)
              current_price = pos.get('markPrice', 0.0) or 0.0
              pos_value = pos.get('collateral', 0.0)
              current_positions_value += abs(pos_value)  # Absolute value for total exposure
              contract_size = pos.get('contractSize', 1.0)
              contract_value += notional / contract_size # Approximate contract value

              pos_data = {
                  'symbol': pos.get('symbol', ''),
                  'quantity': quantity,
                  'entry_price': pos.get('entryPrice', 0.0),
                  'current_price': current_price,
                  'liquidation_price': pos.get('liquidationPrice'),
                  'unrealized_pnl': unrealized_pnl_pos,
                  'leverage': pos.get('leverage', 1.0),
                  'notional_usd': notional,
                  'side': pos.get('side', ''),  # 'long' or 'short'
                  'stopLoss': pos.get('stopLossPrice'),
                  'takeProfit': pos.get('takeProfitPrice'),
              }
              pos_list.append(pos_data)

      # Total cash value (account equity)
      total_cash_value = available_cash + total_unrealized_pnl

      # Current total return (placeholder: based on unrealized PnL relative to available cash)
      # In production, compute from initial balance
      current_total_return = (total_unrealized_pnl / max(available_cash, 1.0)) * 100 if available_cash > 0 else 0.0

      # Sharpe ratio (placeholder: requires historical returns; set to 0 for now)
      sharpe_ratio = 0.0

      return {
          'currentPositionsValue': current_positions_value,
          'contractValue': abs(contract_value),  # Absolute for total exposure
          'totalCashValue': total_cash_value,
          'availableCash': available_cash,
          'currentTotalReturn': current_total_return,
          'positions': pos_list,
          'sharpeRatio': sharpe_ratio
      }

    except Exception as e:
        #print(e)
        # In a real implementation, handle errors more gracefully
        return {
            'currentPositionsValue': 0.0,
            'contractValue': 0.0,
            'totalCashValue': 0.0,
            'availableCash': 0.0,
            'currentTotalReturn': 0.0,
            'positions': [],
            'sharpeRatio': 0.0,
            'error': str(e)
        }
        
def format_account_info(account_info: Dict[str, Any]) -> str:
    """Format the account information into a readable string for prompts."""
    if 'error' in account_info:
        return f"Error in account info: {account_info['error']}"

    current_total_return = account_info['currentTotalReturn']
    available_cash = account_info['availableCash']
    total_cash_value = account_info['totalCashValue']
    positions = account_info['positions']

    pos_strings = []
    for pos in positions:
        pos_dict = {
            'symbol': pos['symbol'],
            'quantity': pos['quantity'],
            'entry_price': pos['entry_price'],
            'current_price': pos['current_price'],
            'liquidation_price': pos['liquidation_price'],
            'unrealized_pnl': pos['unrealized_pnl'],
            'leverage': pos['leverage'],
            'notional_usd': pos['notional_usd'],
            'side': pos['side'],
            'stopLoss': pos['stopLoss'],
            'takeProfit': pos['takeProfit'],
        }
        pos_strings.append(json.dumps(pos_dict))

    formatted_positions = '\n'.join(pos_strings) if pos_strings else 'None'

    return f"""
Current Total Return (percent): {current_total_return * 100}%
Available Cash: {available_cash}
Current Account Value: {total_cash_value}
Positions: {formatted_positions}"""
        
        
def get_market_state(symbol: str) -> Dict[str, Any]:
    """Get the current market state for a given symbol from Hyperliquid using CCXT and pandas_ta.
    
    Args:
        symbol: Trading pair, e.g., "BTC/USDC:USDC"
    
    Returns:
        Dict matching the structure: current_price, current_ema20, current_macd, current_rsi,
        open_interest, funding_rate, intraday, longer_term
    """
    try:
        # Normalize symbol for Hyperliquid (perps are like "BTC/USDC:USDC")
        normalized_symbol = symbol

        # Fetch 1-minute OHLCV data (last 100 candles for intraday analysis)
        ohlcv1m = exchange.fetch_ohlcv(normalized_symbol, "1m", limit=100)

        # Fetch 4-hour OHLCV data (last 100 candles for longer-term context)
        ohlcv4h = exchange.fetch_ohlcv(normalized_symbol, "4h", limit=100)

        # Convert to DataFrames for pandas_ta
        df1m = pd.DataFrame(ohlcv1m, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df4h = pd.DataFrame(ohlcv4h, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])

        # Calculate intraday indicators (1-minute timeframe)
        df1m['ema20'] = ta.ema(df1m['close'], length=20)
        macd1m = ta.macd(df1m['close'])
        df1m['macd'] = macd1m['MACD_12_26_9']
        df1m['rsi7'] = ta.rsi(df1m['close'], length=7)
        df1m['rsi14'] = ta.rsi(df1m['close'], length=14)

        # Calculate longer-term indicators (4-hour timeframe)
        df4h['ema20'] = ta.ema(df4h['close'], length=20)
        df4h['ema50'] = ta.ema(df4h['close'], length=50)
        df4h['atr3'] = ta.atr(df4h['high'], df4h['low'], df4h['close'], length=3)
        df4h['atr14'] = ta.atr(df4h['high'], df4h['low'], df4h['close'], length=14)
        macd4h = ta.macd(df4h['close'])
        df4h['macd'] = macd4h['MACD_12_26_9']
        df4h['rsi14'] = ta.rsi(df4h['close'], length=14)

        # Get last 10 values for intraday series
        last10_mid_prices = df1m['close'].tail(10).tolist()
        last10_ema20 = df1m['ema20'].tail(10).fillna(0).astype(float).tolist()
        last10_macd = df1m['macd'].tail(10).fillna(0).astype(float).tolist()
        last10_rsi7 = df1m['rsi7'].tail(10).fillna(0).astype(float).tolist()
        last10_rsi14 = df1m['rsi14'].tail(10).fillna(0).astype(float).tolist()

        # Get last 10 MACD and RSI values for 4-hour timeframe
        last10_macd4h = df4h['macd'].tail(10).fillna(0).astype(float).tolist()
        last10_rsi14_4h = df4h['rsi14'].tail(10).fillna(0).astype(float).tolist()

        # Current values (latest)
        current_price = float(df1m['close'].iloc[-1]) if not df1m.empty else 0.0
        current_ema20 = float(df1m['ema20'].iloc[-1]) if not df1m.empty and pd.notna(df1m['ema20'].iloc[-1]) else 0.0
        current_macd = float(df1m['macd'].iloc[-1]) if not df1m.empty and pd.notna(df1m['macd'].iloc[-1]) else 0.0
        current_rsi = float(df1m['rsi7'].iloc[-1]) if not df1m.empty and pd.notna(df1m['rsi7'].iloc[-1]) else 0.0

        # Fetch open interest and funding rate for perpetual futures
        open_interest_data = {'latest': 0.0, 'average': 0.0}
        funding_rate = 0.0

        # Fetch open interest
        open_interest = exchange.fetch_open_interest(normalized_symbol)
        if open_interest and 'openInterestAmount' in open_interest:
            open_interest_data['latest'] = float(open_interest['openInterestAmount'])
            open_interest_data['average'] = open_interest_data['latest']  # Using same value as average

        # Fetch funding rate
        funding_rates = exchange.fetch_funding_rate(normalized_symbol)
        if funding_rates and 'fundingRate' in funding_rates:
            funding_rate = float(funding_rates['fundingRate'])

        # Calculate average volume for 4-hour timeframe
        average_volume_4h = float(df4h['volume'].mean()) if not df4h.empty else 0.0
        current_volume_4h = float(df4h['volume'].iloc[-1]) if not df4h.empty else 0.0

        return {
            'current_price': current_price,
            'current_ema20': current_ema20,
            'current_macd': current_macd,
            'current_rsi': current_rsi,
            'open_interest': open_interest_data,
            'funding_rate': funding_rate,
            'intraday': {
                'mid_prices': last10_mid_prices,
                'ema_20': last10_ema20,
                'macd': last10_macd,
                'rsi_7': last10_rsi7,
                'rsi_14': last10_rsi14,
            },
            'longer_term': {
                'ema_20': float(df4h['ema20'].iloc[-1]) if not df4h.empty and pd.notna(df4h['ema20'].iloc[-1]) else 0.0,
                'ema_50': float(df4h['ema50'].iloc[-1]) if not df4h.empty and pd.notna(df4h['ema50'].iloc[-1]) else 0.0,
                'atr_3': float(df4h['atr3'].iloc[-1]) if not df4h.empty and pd.notna(df4h['atr3'].iloc[-1]) else 0.0,
                'atr_14': float(df4h['atr14'].iloc[-1]) if not df4h.empty and pd.notna(df4h['atr14'].iloc[-1]) else 0.0,
                'current_volume': current_volume_4h,
                'average_volume': average_volume_4h,
                'macd': last10_macd4h,
                'rsi_14': last10_rsi14_4h,
            },
        }
    except Exception as error:
        print(f"Error fetching market state: {error}")
        return {
            'current_price': 0.0,
            'current_ema20': 0.0,
            'current_macd': 0.0,
            'current_rsi': 0.0,
            'open_interest': {'latest': 0.0, 'average': 0.0},
            'funding_rate': 0.0,
            'intraday': {
                'mid_prices': [],
                'ema_20': [],
                'macd': [],
                'rsi_7': [],
                'rsi_14': [],
            },
            'longer_term': {
                'ema_20': 0.0,
                'ema_50': 0.0,
                'atr_3': 0.0,
                'atr_14': 0.0,
                'current_volume': 0.0,
                'average_volume': 0.0,
                'macd': [],
                'rsi_14': [],
            }
        }    
    
def format_market_state(state: Dict[str, Any]) -> str:
    """Format the market state into a readable string for prompts."""
    if 'error' in state:
        return f"Error in market state: {state['error']}"

    oi_latest = state['open_interest']['latest']
    oi_average = state['open_interest']['average']
    funding_rate = state['funding_rate']
    intraday = state['intraday']
    longer_term = state['longer_term']

    return f"""
Current Market State:
current_price = {state['current_price']}, current_ema20 = {state['current_ema20']:.3f}, current_macd = {state['current_macd']:.3f}, current_rsi (7 period) = {state['current_rsi']:.3f}

In addition, here is the latest open interest and funding rate for perps:

Open Interest: Latest: {oi_latest:.2f} Average: {oi_average:.2f}

Funding Rate: {funding_rate:.2e}

Intraday series (by minute, oldest → latest):

Mid prices: [{', '.join(f"{v:.1f}" for v in intraday['mid_prices'])}]

EMA indicators (20‑period): [{', '.join(f"{v:.3f}" for v in intraday['ema_20'])}]

MACD indicators: [{', '.join(f"{v:.3f}" for v in intraday['macd'])}]

RSI indicators (7‑Period): [{', '.join(f"{v:.3f}" for v in intraday['rsi_7'])}]

RSI indicators (14‑Period): [{', '.join(f"{v:.3f}" for v in intraday['rsi_14'])}]

Longer‑term context (4‑hour timeframe):

20‑Period EMA: {longer_term['ema_20']:.3f} vs. 50‑Period EMA: {longer_term['ema_50']:.3f}

3‑Period ATR: {longer_term['atr_3']:.3f} vs. 14‑Period ATR: {longer_term['atr_14']:.3f}

Current Volume: {longer_term['current_volume']:.3f} vs. Average Volume: {longer_term['average_volume']:.3f}

MACD indicators: [{', '.join(f"{v:.3f}" for v in longer_term['macd'])}]

RSI indicators (14‑Period): [{', '.join(f"{v:.3f}" for v in longer_term['rsi_14'])}]
""".strip()    
    

def create_order(symbol: str, side: str, size: float, price: float, leverage: float = 10, tp_price: Optional[float] = None, sl_price: Optional[float] = None) -> Dict[str, Any]:
    """Create an order on Hyperliquid: set leverage (isolated), place limit order, TP limit, SL limit.
    
    Args:
        symbol: Trading pair, e.g., "BTC/USDC:USDC"
        side: 'buy' or 'sell'
        size: Order size (quantity)
        price: Limit price for main order
        leverage: Leverage to set (default 10)
        tp_price: Take profit price (default None)
        sl_price: Stop loss price (default None)
    
    Returns:
        Dict with order details or error
    """
    try:
        # Normalize symbol if needed
        normalized_symbol = symbol

        # Step 1: Set leverage (isolated mode for Hyperliquid perps)
        exchange.set_leverage(leverage, normalized_symbol, params={'marginMode': 'isolated'})

        # Step 2: Place main limit order
        main_order = exchange.create_order(
            normalized_symbol,
            'limit',
            side,
            size,
            price,
            params={}
        )

        # Step 3: Determine opposite side for TP and SL
        opp_side = 'sell' if side == 'buy' else 'buy'

        # Step 4: Place TP limit order (reduce_only) if tp_price is provided
        tp_order_id = None
        if tp_price is not None:
            tp_order = exchange.create_order(
                normalized_symbol,
                'market',
                opp_side,
                size,
                tp_price,
                params={'reduceOnly': True, 'takeProfitPrice': tp_price}
            )
            tp_order_id = tp_order['id']

        # Step 5: Place SL limit order (reduce_only) if sl_price is provided
        sl_order_id = None
        if sl_price is not None:
            sl_order = exchange.create_order(
                normalized_symbol,
                'market',
                opp_side,
                size,
                sl_price,
                params={'reduceOnly': True, 'stopLossPrice': sl_price}
            )
            sl_order_id = sl_order['id']

        return {
            'main_order_id': main_order['id'],
            'tp_order_id': tp_order_id,
            'sl_order_id': sl_order_id,
            'status': 'success'
        }
    except Exception as e:
        return {
            'error': str(e),
            'status': 'failed'
        }
    
def get_current_price(symbol: str) -> float:
    ticker = exchange.fetch_ticker(symbol)
    return (ticker['bid'] + ticker['ask']) / 2.0
  
    
if __name__ == "__main__":
    mcp.run(transport="stdio")
