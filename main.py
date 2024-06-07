from pytoniq import WalletV4R2, LiteClientLike, Address, LiteBalancer
import toml
from stonfi import RouterV1, PoolV1, JettonRoot, JettonWallet, PTON_V1_ADDRESS, HTTPAPI
from stonfi.utils import get_jetton_decimals, get_pool_readiness
import asyncio
import random

GAS = 320000000

async def retry_operation(operation, *args, **kwargs):
    max_attempts = 5
    for attempt in range(max_attempts):
        try:
            return await operation(*args, **kwargs)
        except Exception as e:
            if attempt < max_attempts - 1:
                print(f"Attempt {attempt + 1} failed, retrying...")
                await asyncio.sleep(1)  # задержка перед повторной попыткой
            else:
                print("All attempts failed.")
                raise e

async def check_liquidity(pool: PoolV1, token_address: Address, provider: LiteClientLike, amount: float):
    print('liquidity check')
    if not (await retry_operation(get_pool_readiness, pool, provider)):
        return False
    
    amount = round(amount * 1e9)
    
    # STONFI LIQUIDITY CHECK:
    print('advanced liquidity check')
    data = await retry_operation(pool.get_data, provider)
    reserves = [
        data['reserve0'],
        data['reserve1']
    ]
    wallets = [
        JettonWallet(data['token0_wallet_address']),
        JettonWallet(data['token1_wallet_address'])
    ]
    jettons = [
        JettonRoot((await retry_operation(wallets[0].get_wallet_data, provider))[2]),
        JettonRoot((await retry_operation(wallets[1].get_wallet_data, provider))[2])
    ]
    if jettons[0].address == token_address:
        ton_index = 1
    else:
        ton_index = 0
    if reserves[ton_index] < amount:
        return False
    return True

async def check_supply_percentage(pool: PoolV1, token_address: Address, provider: LiteClientLike):
    print('checking supply percentage')
    data = await retry_operation(pool.get_data, provider)
    reserves = [
        data['reserve0'],
        data['reserve1']
    ]
    wallets = [
        JettonWallet(data['token0_wallet_address']),
        JettonWallet(data['token1_wallet_address'])
    ]
    jettons = [
        JettonRoot((await retry_operation(wallets[0].get_wallet_data, provider))[2]),
        JettonRoot((await retry_operation(wallets[1].get_wallet_data, provider))[2])
    ]
    if jettons[0].address == token_address:
        token_reserve = reserves[0]
    else:
        token_reserve = reserves[1]

    total_supply = await retry_operation(jettons[0].get_total_supply, provider)
    supply_percentage = (token_reserve / total_supply) * 100

    if supply_percentage < 1:
        return False
    return True

async def get_price(pool: PoolV1, token_address: Address, provider: LiteClientLike, router: RouterV1):
    print('get price')
    decimals = await retry_operation(get_jetton_decimals, token_address)
    amount = round(1 * 10 ** decimals)
    out = await retry_operation(pool.get_expected_outputs, amount, (await retry_operation(JettonRoot(token_address).get_wallet, router.address, provider)).address, provider)
    return out['jetton_to_receive'] / 10 ** decimals

async def main():
    query_id = random.randint(1, 9999999)
    config = toml.load('config.toml')
    amount = config['amount']
    provider = LiteBalancer.from_mainnet_config(2)
    await retry_operation(provider.start_up)
    wallet = await retry_operation(WalletV4R2.from_mnemonic, provider, config['seed'].split())
    router = RouterV1()
    token_address = Address(config['token_address'])
    pool: PoolV1 = await retry_operation(router.get_pool, Address(PTON_V1_ADDRESS), token_address, provider)
    api = HTTPAPI()
    print(repr(provider))
    while not await retry_operation(check_liquidity, pool, token_address, provider, amount):
        pass
    print('liquidity found')

    while not await retry_operation(check_supply_percentage, pool, token_address, provider):
        pass
    print('sufficient supply percentage found')

    params = await retry_operation(router.build_swap_ton_to_jetton_tx_params,
                                   wallet.address, token_address, round(amount * 1e9), 1, provider, query_id=query_id)
    await retry_operation(wallet.transfer, params['to'], params['amount'], params['payload'])
    buy_price = await retry_operation(get_price, pool, token_address, provider, router)
    print('price before buy:', buy_price)
    await asyncio.sleep(config['sleeptime'])
    buy_price = await retry_operation(get_price, pool, token_address, provider, router)
    print('price after buy:', buy_price)
    while True:
        price = await retry_operation(get_price, pool, token_address, provider, router)
        print(price)
        if price > buy_price + (buy_price / 100 * config['percent']):
            print('price before sell:', price)
            break
    balance = await retry_operation((await retry_operation(JettonRoot(token_address).get_wallet, wallet.address, provider)).get_balance, provider)
    print('balance:', balance)
    params = await retry_operation(router.build_swap_jetton_to_ton_tx_params,
                                   wallet.address, token_address, balance, round(amount * 1e9), provider, query_id=query_id, gas_amount=GAS)
    await retry_operation(wallet.transfer, params['to'], params['amount'], params['payload'])
    await asyncio.sleep(150)
    sell_price = await retry_operation(get_price, pool, token_address, provider, router)
    print('price after sell:', sell_price)
    profit = (sell_price - buy_price) * amount
    print('profit:', profit)
    await retry_operation(provider.close_all)

if __name__ == '__main__':
    asyncio.run(main())
