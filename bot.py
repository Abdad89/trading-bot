import asyncio
import logging
import pandas as pd
import ta
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from pocketoptionapi_async import AsyncPocketOptionClient, OrderDirection

# إعدادات التسجيل (Logging)
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ==========================================
# إعدادات البوت
# ==========================================
TELEGRAM_TOKEN = "8227107106:AAGllTJPBckGFPWeSxVgfOOtVZC-uss_H8o"

# SSID الجديد - sessionToken
SSID = '42["auth",{"sessionToken":"a419607649f72d0af7bee8ef7f36e60f","uid":"110139812","lang":"ar","isDemo":0,"platform":2}]'

# إعدادات التداول
TRADE_AMOUNT = 1.0  # 1 دولار
TRADE_DURATION = 60  # 1 دقيقة (60 ثانية)
ASSETS = ["EURUSD_otc", "GBPUSD_otc", "AUDUSD_otc"]  # الأصول

# متغيرات عامة
is_trading = False
po_client = None

# ==========================================
# استراتيجية التداول
# ==========================================
def analyze_strategy(df):
    """
    تحليل البيانات بناءً على استراتيجية EMA50, EMA200, RSI
    """
    if len(df) < 200:
        logger.info(f"Not enough candles: {len(df)}")
        return None

    # حساب المؤشرات
    df = df.copy()
    df['ema50'] = ta.trend.ema_indicator(df['close'], window=50)
    df['ema200'] = ta.trend.ema_indicator(df['close'], window=200)
    df['rsi'] = ta.momentum.rsi(df['close'], window=14)

    # جلب آخر شمعتين
    last_candle = df.iloc[-1]
    prev_candle = df.iloc[-2]

    logger.info(f"Price={last_candle['close']:.5f} EMA50={last_candle['ema50']:.5f} EMA200={last_candle['ema200']:.5f} RSI={last_candle['rsi']:.1f}")

    # شروط الشراء (CALL)
    uptrend = (last_candle['close'] > last_candle['ema50']) and \
              (last_candle['close'] > last_candle['ema200']) and \
              (last_candle['ema50'] > last_candle['ema200'])
    rsi_cross_up = (prev_candle['rsi'] < 30) and (last_candle['rsi'] >= 30)
    bullish_candle = last_candle['close'] > last_candle['open']

    if uptrend and rsi_cross_up and bullish_candle:
        return OrderDirection.CALL

    # شروط البيع (PUT)
    downtrend = (last_candle['close'] < last_candle['ema50']) and \
                (last_candle['close'] < last_candle['ema200']) and \
                (last_candle['ema50'] < last_candle['ema200'])
    rsi_cross_down = (prev_candle['rsi'] > 70) and (last_candle['rsi'] <= 70)
    bearish_candle = last_candle['close'] < last_candle['open']

    if downtrend and rsi_cross_down and bearish_candle:
        return OrderDirection.PUT

    return None

# ==========================================
# حلقة التداول التلقائي
# ==========================================
async def auto_trading_loop(context: ContextTypes.DEFAULT_TYPE):
    global is_trading, po_client
    chat_id = context.job.chat_id

    try:
        # الاتصال بالمنصة
        logger.info("Connecting to Pocket Option...")
        po_client = AsyncPocketOptionClient(SSID, is_demo=False, enable_logging=True)
        await po_client.connect()
        
        await context.bot.send_message(
            chat_id=chat_id, 
            text="✅ تم الاتصال بمنصة Pocket Option بنجاح!\nجاري البحث عن فرص تداول على:\n• EURUSD_otc\n• GBPUSD_otc\n• AUDUSD_otc"
        )

        check_count = 0
        while is_trading:
            check_count += 1
            found_signal = False
            
            for asset in ASSETS:
                if not is_trading:
                    break
                
                try:
                    # جلب بيانات الشموع
                    candles_df = await po_client.get_candles_dataframe(asset=asset, timeframe=60)
                    
                    if candles_df is not None and not candles_df.empty:
                        signal = analyze_strategy(candles_df)
                        
                        if signal:
                            found_signal = True
                            direction_str = "🟢 صعود (CALL)" if signal == OrderDirection.CALL else "🔴 هبوط (PUT)"
                            await context.bot.send_message(
                                chat_id=chat_id, 
                                text=f"🚨 إشارة تداول!\nالأصل: {asset}\nالاتجاه: {direction_str}\nجاري فتح الصفقة..."
                            )
                            
                            # فتح الصفقة
                            order = await po_client.place_order(
                                asset=asset, 
                                amount=TRADE_AMOUNT, 
                                direction=signal, 
                                duration=TRADE_DURATION
                            )
                            
                            await context.bot.send_message(
                                chat_id=chat_id, 
                                text=f"✅ تم فتح الصفقة!\nرقم: {order.order_id}\nالمبلغ: ${order.amount}\nانتظر 60 ثانية للنتيجة..."
                            )
                            
                            # انتظار انتهاء الصفقة
                            await asyncio.sleep(TRADE_DURATION + 5)
                            
                    else:
                        logger.warning(f"No candles data for {asset}")
                        
                except Exception as e:
                    logger.error(f"Error trading {asset}: {e}")
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=f"⚠️ خطأ في {asset}: {str(e)[:100]}"
                    )
            
            # إرسال تقرير كل 10 فحوصات
            if check_count % 10 == 0:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=f"🔍 جاري البحث... (فحص #{check_count})\nلم تتوفر إشارة بعد. الاستراتيجية تنتظر الشروط المثالية."
                )
            
            # انتظار 10 ثواني قبل الفحص التالي
            await asyncio.sleep(10)

    except Exception as e:
        logger.error(f"Connection error: {e}")
        await context.bot.send_message(
            chat_id=chat_id, 
            text=f"❌ خطأ في الاتصال بـ Pocket Option:\n{str(e)}\n\nتحقق من SSID وأعد المحاولة."
        )
        is_trading = False
    finally:
        if po_client:
            try:
                await po_client.disconnect()
            except:
                pass

# ==========================================
# أوامر تيليغرام
# ==========================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        ['▶️ تشغيل التداول', '⏸️ إيقاف التداول'],
        ['📊 حالة الحساب', '⚙️ الإعدادات']
    ]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    await update.message.reply_text(
        "مرحباً بك في بوت التداول التلقائي لـ Pocket Option! 🤖\n\n"
        "الاستراتيجية: EMA50 + EMA200 + RSI\n"
        "المبلغ: $1 | المدة: 1 دقيقة\n\n"
        "اضغط ▶️ تشغيل التداول للبدء:",
        reply_markup=reply_markup
    )

async def handle_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global is_trading
    text = update.message.text
    chat_id = update.message.chat_id

    if text == '▶️ تشغيل التداول':
        if is_trading:
            await update.message.reply_text("⚠️ التداول يعمل بالفعل!")
            return
        
        is_trading = True
        await update.message.reply_text("🚀 جاري الاتصال بـ Pocket Option...")
        context.job_queue.run_once(auto_trading_loop, 1, chat_id=chat_id)

    elif text == '⏸️ إيقاف التداول':
        if not is_trading:
            await update.message.reply_text("⚠️ التداول متوقف بالفعل!")
            return
        is_trading = False
        await update.message.reply_text("🛑 تم إيقاف التداول.")

    elif text == '📊 حالة الحساب':
        status = "🟢 يعمل" if is_trading else "🔴 متوقف"
        await update.message.reply_text(f"📊 حالة البوت: {status}")

    elif text == '⚙️ الإعدادات':
        await update.message.reply_text(
            f"⚙️ الإعدادات الحالية:\n"
            f"• المبلغ: ${TRADE_AMOUNT}\n"
            f"• المدة: {TRADE_DURATION} ثانية\n"
            f"• الأصول: {', '.join(ASSETS)}\n"
            f"• الاستراتيجية: EMA50/200 + RSI"
        )

def main():
    application = Application.builder().token(TELEGRAM_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_messages))
    logger.info("Starting bot...")
    application.run_polling()

if __name__ == '__main__':
    main()
