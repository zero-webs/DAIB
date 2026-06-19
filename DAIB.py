import tkinter as tk
from tkinter import messagebox, simpledialog
import threading
import discord
import requests
import asyncio
from collections import deque
import random
import os
import time
import json

# =========================
# GLOBALS & STORAGE
# =========================

bot = None
bot_thread = None
running = False

user_limits = {}
DEFAULT_LIMIT = 17

activated_users = {}
regeneration_trackers = set()

DISCORD_TOKEN = ""
OPENROUTER_API_KEY = ""

AUTHORIZED_USERS = {1507727597428146317}
TARGET_CHANNEL_ID = 1517569331255312607  # The only allowed text channel

BOT_MODE = "normal"
STEALTH_MODE = False
FORCED_MESSAGE = None
LAST_CHANNEL = None
LAST_USER_VOICE_STATE = None

SOUNDS_DIR = "sounds"
channel_active_users = {}

# Trade tracking state structure
active_trades = {}
pending_takes = {}
pending_gives = {}

# Role Shop System
ROLE_SHOP_FILE = "role_shop.json"
role_shop = {}  # { "001": { "role_id": 123456789, "role_name": "...", "price": 100, "tradeable": True, "sellable": True }, ... }
user_inventory = {}  # { user_id: { "001": {...}, ... }, ... }

# User Trade Status Settings
TRADE_STATUS_FILE = "trade_status.json"
user_trade_settings = {}  # { user_id: { "accept_trades": "all" or "friends" or "none" }, ... }

ECONOMY_FILE = "economy.json"
user_wallets = {}
user_permissions = {}

# Load all persistent data
def load_all_data():
    global role_shop, user_inventory, user_trade_settings, user_wallets, user_permissions, user_limits
    
    if os.path.exists(ROLE_SHOP_FILE):
        try:
            with open(ROLE_SHOP_FILE, "r") as f:
                role_shop = json.load(f)
        except Exception as e:
            print("Failed to load role shop:", e)
    
    if os.path.exists("user_inventory.json"):
        try:
            with open("user_inventory.json", "r") as f:
                data = json.load(f)
                user_inventory = {int(k): v for k, v in data.items()}
        except Exception as e:
            print("Failed to load user inventory:", e)
    
    if os.path.exists(TRADE_STATUS_FILE):
        try:
            with open(TRADE_STATUS_FILE, "r") as f:
                data = json.load(f)
                user_trade_settings = {int(k): v for k, v in data.items()}
        except Exception as e:
            print("Failed to load trade settings:", e)
    
    if os.path.exists(ECONOMY_FILE):
        try:
            with open(ECONOMY_FILE, "r") as f:
                data = json.load(f)
                user_wallets = {int(k): v for k, v in data.get("wallets", {}).items()}
                user_permissions = {int(k): v for k, v in data.get("permissions", {}).items()}
                user_limits = {int(k): v for k, v in data.get("limits", {}).items()}
        except Exception as e:
            print("Failed to load economy:", e)

load_all_data()

def save_role_shop():
    try:
        with open(ROLE_SHOP_FILE, "w") as f:
            json.dump(role_shop, f, indent=2)
    except Exception as e:
        print("Failed to save role shop:", e)

def save_user_inventory():
    try:
        with open("user_inventory.json", "w") as f:
            json.dump({str(k): v for k, v in user_inventory.items()}, f, indent=2)
    except Exception as e:
        print("Failed to save user inventory:", e)

def save_trade_settings():
    try:
        with open(TRADE_STATUS_FILE, "w") as f:
            json.dump({str(k): v for k, v in user_trade_settings.items()}, f, indent=2)
    except Exception as e:
        print("Failed to save trade settings:", e)

def save_economy():
    try:
        with open(ECONOMY_FILE, "w") as f:
            json.dump({
                "wallets": {str(k): v for k, v in user_wallets.items()},
                "permissions": {str(k): v for k, v in user_permissions.items()},
                "limits": {str(k): v for k, v in user_limits.items()}
            }, f)
    except Exception as e:
        print("Failed to save economy:", e)

def get_coins(uid):
    if uid not in user_wallets:
        user_wallets[uid] = 0
        save_economy()
    return user_wallets[uid]

def add_coins(uid, amount):
    user_wallets[uid] = max(0, get_coins(uid) + amount)
    save_economy()

def check_permission(uid, perm_node):
    if uid in AUTHORIZED_USERS:
        return True
    if uid not in user_permissions:
        return False
    return user_permissions[uid].get(perm_node, False)

def grant_permission(uid, perm_node, value=True):
    if uid not in user_permissions:
        user_permissions[uid] = {}
    user_permissions[uid][perm_node] = value
    save_economy()

# =========================
# MEMORY SYSTEM
# =========================

memory = {}

def get_memory(channel_id):
    if channel_id not in memory:
        memory[channel_id] = deque(maxlen=30)
    return memory[channel_id]

def format_memory(channel_id):
    return "\n".join(get_memory(channel_id))

# =========================
# PERSONALITY SYSTEM
# =========================

DEFAULT_PERSONALITY = "You are XBot. No AI assistant behavior. No roleplay actions."

def get_personality():
    text = personality_entry.get("1.0", tk.END).strip()
    return text if text else DEFAULT_PERSONALITY

# =========================
# AI FUNCTION (TEXT ONLY)
# =========================

def ask_ai(api_key, prompt, is_authorized, channel_id, uid=None, autonomous=False):
    global BOT_MODE

    mode_text = {
        "normal": "NORMAL MODE",
        "chill": "CHILL MODE: calm",
        "aggressive": "AGGRESSIVE MODE: dominant"
    }[BOT_MODE]

    history = format_memory(channel_id)
    personality = get_personality()

    friendship_status = ""
    if uid and check_permission(uid, "friendship"):
        friendship_status = "\nNOTIFICATION: The current user interacting with you bought 'Friendship' from your shop. Treat them like an absolute close friend, homie, or VIP."

    system_behavior = (
        f"{mode_text}\n"
        f"{personality}\n\n"
        "You are Bart.\n"
        "You remember recent conversation history.\n"
        "You can see usernames, displaynames, mentions, replies, channel names.\n"
        f"Talk casually like a genuine Discord user. Use slang, lowercase, or typos if it fits your vibe.{friendship_status}\n"
        "CRITICAL: You are allowed and encouraged to tag/mention users using <@user_id> if you want to get their attention, call them out, or reply directly to them.\n"
    )

    if autonomous:
        system_behavior += "CONTEXT: You are sending this message completely unprompted out of nowhere because you felt like talking."
    else:
        system_behavior += "Talk casually like a Discord user."

    user_content = f"CHAT HISTORY:\n{history}\n\nUSER PROMPT / CONTEXT:\n{prompt}"

    try:
        response = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "http://localhost",
                "X-Title": "XBot"
            },
            json={
                "model": "google/gemini-2.5-flash", 
                "max_tokens": 100,  
                "messages": [
                    {
                        "role": "system",
                        "content": system_behavior
                    },
                    {
                        "role": "user",
                        "content": user_content
                    }
                ]
            }
        )

        data = response.json()
        if response.status_code != 200 or "choices" not in data:
            return "AI error 💀"

        return data["choices"][0]["message"]["content"]

    except Exception as e:
        return "AI error 💀"

# =========================
# DISCORD BOT
# =========================

def start_bot():
    global bot, STEALTH_MODE, FORCED_MESSAGE, LAST_CHANNEL

    if not os.path.exists(SOUNDS_DIR):
        os.makedirs(SOUNDS_DIR)

    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True
    intents.voice_states = True 

    bot = discord.Client(intents=intents)

    async def regenerate_user_limit(uid):
        global user_limits, regeneration_trackers
        await asyncio.sleep(900)  
        user_limits[uid] = user_limits.get(uid, 0) + 17
        save_economy()
        regeneration_trackers.remove(uid)

    async def autonomous_chatter_loop():
        await bot.wait_until_ready()
        while not bot.is_closed():
            await asyncio.sleep(random.randint(1200, 2700))
            
            target_channel = bot.get_channel(TARGET_CHANNEL_ID)
            if target_channel:
                try:
                    recent_users = channel_active_users.get(target_channel.id, [])
                    if recent_users:
                        target_user = random.choice(recent_users)
                        auto_prompt = f"Say something out of nowhere. You can mention <@{target_user['id']}>."
                    else:
                        auto_prompt = "Say something completely out of nowhere to the chat."

                    async with target_channel.typing():
                        reply = ask_ai(OPENROUTER_API_KEY, auto_prompt, True, target_channel.id, autonomous=True)
                    
                    if reply and reply != "AI error 💀":
                        get_memory(target_channel.id).append(f"Bart (Autonomous): {reply}")
                        await target_channel.send(reply)
                except Exception as e:
                    print("Autonomous chatter failed:", e)

    async def join_and_play_audio(target_vc):
        try:
            vc_client = await target_vc.connect()
            start_time = time.time()
            while time.time() - start_time < 60 and vc_client.is_connected():
                sound_files = [f for f in os.listdir(SOUNDS_DIR) if f.endswith(('.mp3', '.wav'))]
                if sound_files:
                    sound_path = os.path.join(SOUNDS_DIR, random.choice(sound_files))
                    vc_client.play(discord.FFmpegPCMAudio(sound_path))
                    elapsed = 0
                    while vc_client.is_playing() and elapsed < 40:
                        await asyncio.sleep(1)
                        elapsed += 1
                else:
                    await asyncio.sleep(10)
                    break
                await asyncio.sleep(random.randint(10, 20))
            await vc_client.disconnect()
        except:
            if bot.voice_clients:
                for vc in bot.voice_clients:
                    try: await vc.disconnect()
                    except: pass

    async def voice_cycle_loop():
        await bot.wait_until_ready()
        while not bot.is_closed():
            await asyncio.sleep(300)
            target_vc = None
            if LAST_USER_VOICE_STATE and LAST_USER_VOICE_STATE.channel:
                target_vc = LAST_USER_VOICE_STATE.channel
            if not target_vc:
                for guild in bot.guilds:
                    for vc in guild.voice_channels:
                        if len(vc.members) > 0:
                            target_vc = vc
                            break
                    if target_vc: break
            if target_vc:
                await join_and_play_audio(target_vc)

    @bot.event
    async def on_ready():
        print(f"Logged in as {bot.user}")
        bot.loop.create_task(autonomous_chatter_loop())
        bot.loop.create_task(voice_cycle_loop())

    @bot.event
    async def on_message(message):
        global LAST_CHANNEL, activated_users, user_limits, regeneration_trackers, channel_active_users, LAST_USER_VOICE_STATE
        global active_trades, pending_takes, pending_gives

        if message.author.bot:
            return

        if isinstance(message.channel, discord.DMChannel):
            return

        if message.channel.id != TARGET_CHANNEL_ID:
            return

        LAST_CHANNEL = message.channel
        if hasattr(message.author, 'voice'):
            LAST_USER_VOICE_STATE = message.author.voice

        content = message.content.strip()
        uid = message.author.id
        content_lower = content.lower()

        if content in ["", ".", "..."]:
            return

        # ===================================================
        # ROLE SHOP SYSTEM
        # ===================================================

        if content_lower == "!buyrole":
            if not role_shop:
                await message.reply("❌ No roles available for purchase.")
                return

            roles_str = "\n".join([f"**[{code}]** {info['role_name']} - **{info['price']} Coins**" for code, info in sorted(role_shop.items())])
            await message.reply(
                f"🛍️ **AVAILABLE ROLES FOR PURCHASE**\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{roles_str}\n\n"
                f"*Type `!buy <code>` to purchase a role*"
            )
            return

        if content_lower.startswith("!buy "):
            code = content[5:].strip()
            if code not in role_shop:
                await message.reply(f"❌ Role code `{code}` not found.")
                return

            role_info = role_shop[code]
            price = role_info["price"]
            role_id = role_info["role_id"]
            coins = get_coins(uid)

            if coins < price:
                await message.reply(f"❌ Not enough coins! Need **{price}**, you have **{coins}**.")
                return

            if uid not in user_inventory:
                user_inventory[uid] = {}

            if code in user_inventory[uid]:
                await message.reply(f"❌ You already own **{role_info['role_name']}**!")
                return

            # Get the user and assign the role
            try:
                member = message.guild.get_member(uid)
                if not member:
                    await message.reply("❌ Error: Could not find you in the server.")
                    return

                role = message.guild.get_role(role_id)
                if not role:
                    await message.reply("❌ Error: Role not found in server.")
                    return

                # Add role to user
                await member.add_roles(role, reason="Purchased from shop")

                # Add to inventory
                user_inventory[uid][code] = role_info.copy()
                add_coins(uid, -price)
                save_user_inventory()

                await message.reply(f"✅ You purchased **{role_info['role_name']}** for **{price} Coins**! The role has been assigned to you.")
            except discord.Forbidden:
                await message.reply("❌ Permission Error: I don't have permission to assign roles.")
            except Exception as e:
                await message.reply(f"❌ Error: {str(e)}")
            return

        if content_lower == "!inventory":
            if uid not in user_inventory or not user_inventory[uid]:
                await message.reply("❌ Your inventory is empty.")
                return

            tradeable_roles = []
            sellable_roles = []

            for code, info in user_inventory[uid].items():
                role_str = f"**[{code}]** {info['role_name']} - **{info['price']} Coins**"
                if info.get("tradeable", False):
                    tradeable_roles.append(role_str)
                if info.get("sellable", False):
                    sellable_roles.append(role_str + f" (Sell for: **{info['price'] // 2} Coins**)")

            inventory_text = "📦 **YOUR INVENTORY**\n━━━━━━━━━━━━━━━━━━━━━━\n"

            if tradeable_roles:
                inventory_text += f"**🔄 TRADEABLE ROLES:**\n" + "\n".join(tradeable_roles) + "\n\n"

            if sellable_roles:
                inventory_text += f"**💰 SELLABLE ROLES:**\n" + "\n".join(sellable_roles) + "\n"

            if not tradeable_roles and not sellable_roles:
                inventory_text += "No tradeable or sellable roles.\n"

            inventory_text += f"\n*Use `!trade @user`, `!sell <code>`*"
            await message.reply(inventory_text)
            return

        if content_lower.startswith("!sell "):
            code = content[6:].strip()
            
            if uid not in user_inventory or code not in user_inventory[uid]:
                await message.reply(f"❌ You don't own role `{code}`.")
                return

            role_info = user_inventory[uid][code]
            if not role_info.get("sellable", False):
                await message.reply(f"❌ **{role_info['role_name']}** is not sellable.")
                return

            # Remove the role from user
            try:
                member = message.guild.get_member(uid)
                role = message.guild.get_role(role_info["role_id"])
                if member and role:
                    await member.remove_roles(role, reason="Sold to shop")
            except:
                pass

            sell_price = role_info["price"] // 2
            add_coins(uid, sell_price)
            del user_inventory[uid][code]
            save_user_inventory()

            await message.reply(f"✅ Sold **{role_info['role_name']}** for **{sell_price} Coins**!")
            return

        if content_lower == "!statussettings":
            if uid not in user_trade_settings:
                user_trade_settings[uid] = {"accept_trades": "all"}

            current_setting = user_trade_settings[uid].get("accept_trades", "all")
            await message.reply(
                f"⚙️ **TRADE STATUS SETTINGS**\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"Current: **{current_setting.upper()}**\n\n"
                f"*Type a command to change:*\n"
                f"`!trade_all` - Accept from everyone\n"
                f"`!trade_friends` - Accept from friends only\n"
                f"`!trade_none` - Don't accept trades"
            )
            return

        if content_lower == "!trade_all":
            user_trade_settings[uid] = {"accept_trades": "all"}
            save_trade_settings()
            await message.reply("✅ You will now accept trades from **everyone**.")
            return

        if content_lower == "!trade_friends":
            user_trade_settings[uid] = {"accept_trades": "friends"}
            save_trade_settings()
            await message.reply("✅ You will now accept trades from **friends only**.")
            return

        if content_lower == "!trade_none":
            user_trade_settings[uid] = {"accept_trades": "none"}
            save_trade_settings()
            await message.reply("✅ You will **not accept any trades**.")
            return

        # Admin !info command
        if content_lower.startswith("!info"):
            if uid == 1507727597428146317:
                parts = content.split()
                if len(parts) < 2:
                    await message.reply("⚠️ Usage: `!info <user_id>`")
                    return
                try:
                    target_id = int(parts[1])
                    t_coins = get_coins(target_id)
                    t_limit = user_limits.get(target_id, DEFAULT_LIMIT)
                    
                    active_abilities = []
                    if check_permission(target_id, "vc_access"): active_abilities.append("Force VC Join (`vc`)")
                    if check_permission(target_id, "stealth_pass"): active_abilities.append("Stealth Pass (`stealth`)")
                    if check_permission(target_id, "friendship"): active_abilities.append("Friendship status (`friendship`)")
                    
                    abilities_str = ", ".join(active_abilities) if active_abilities else "None"
                    
                    await message.reply(
                        f"📊 **User Profile for ID: {target_id}**\n"
                        f"━━━━━━━━━━━━━━━━━━\n"
                        f"🪙 Coins Balance: **{t_coins}**\n"
                        f"📉 Message Limit: **{t_limit}**\n"
                        f"✨ Unlocked Abilities: *{abilities_str}*"
                    )
                except ValueError:
                    await message.reply("❌ Invalid User ID provided.")
            else:
                await message.reply("❌ Access Denied: Admin only.")
            return

        if content_lower in ["!balance", "!wallet", "!cash"]:
            coins = get_coins(uid)
            current_bal = user_limits.get(uid, DEFAULT_LIMIT)
            stealth_perk = "Active" if check_permission(uid, "stealth_pass") else "Inactive"
            await message.reply(
                f"💰 **{message.author.display_name}'s Profile**\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🪙 Bart Coins: **{coins}**\n"
                f"📉 Chat Limit Left: **{current_bal}**\n"
                f"🕶️ Stealth Pass: **{stealth_perk}**"
            )
            return

        if content_lower == "!shop":
            await message.reply(
                "🛒 **BART'S MARKETPLACE** 🛒\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                "🔹 `!buy limit` | **Cost: 50 Coins**\n"
                "   ↳ Extends your chat limit by +15 messages.\n\n"
                "🔹 `!buy vc` | **Cost: 100 Coins**\n"
                "   ↳ Unlock the ability to command: `bart join the vc`.\n\n"
                "🔹 `!buy stealth` | **Cost: 250 Coins**\n"
                "   ↳ Permanent immunity from limit checks!\n\n"
                "🔹 `!buy friendship` | **Cost: 500 Coins**\n"
                "   ↳ Bart treats you as a close companion.\n\n"
                "🔹 `!buy ultimate` | **Cost: 1000 Coins**\n"
                "   ↳ Boost your limit to 100 instantly.\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                "*Type the exact phrase to purchase!*"
            )
            return

        if content_lower.startswith("!buy "):
            item = content_lower[5:].strip()
            coins = get_coins(uid)

            shop_catalog = {
                "limit": 50,
                "vc": 100,
                "stealth": 250,
                "friendship": 500,
                "ultimate": 1000
            }

            if item not in shop_catalog:
                await message.reply("💀 That item doesn't exist. Use `!shop`.")
                return

            cost = shop_catalog[item]
            if coins < cost:
                await message.reply(f"❌ Not enough coins! Need **{cost}**, you have **{coins}**.")
                return

            if item == "limit":
                user_limits[uid] = user_limits.get(uid, DEFAULT_LIMIT) + 15
                add_coins(uid, -cost)
                save_economy()
                await message.reply(f"✅ Spent {cost} Coins. Limit increased by +15!")
            
            elif item == "vc":
                if check_permission(uid, "vc_access"):
                    await message.reply("❌ You already have VC access!")
                    return
                grant_permission(uid, "vc_access", True)
                add_coins(uid, -cost)
                await message.reply(f"✅ Spent {cost} Coins. You can now command `bart join the vc`.")

            elif item == "stealth":
                if check_permission(uid, "stealth_pass"):
                    await message.reply("❌ You already have Stealth Pass!")
                    return
                grant_permission(uid, "stealth_pass", True)
                add_coins(uid, -cost)
                await message.reply(f"✅ Spent {cost} Coins! Your account now has zero limit drain.")

            elif item == "friendship":
                if check_permission(uid, "friendship"):
                    await message.reply("❌ We are already homies!")
                    return
                grant_permission(uid, "friendship", True)
                add_coins(uid, -cost)
                await message.reply(f"✅ Spent {cost} Coins. We are officially tight now.")

            elif item == "ultimate":
                user_limits[uid] = 100
                add_coins(uid, -cost)
                save_economy()
                await message.reply(f"✅ Spent {cost} Coins. Your limit is now **100**!")

            return

        if LAST_CHANNEL.id not in channel_active_users:
            channel_active_users[LAST_CHANNEL.id] = []
        user_info = {"id": uid, "name": message.author.display_name}
        if user_info not in channel_active_users[LAST_CHANNEL.id]:
            channel_active_users[LAST_CHANNEL.id].append(user_info)
            if len(channel_active_users[LAST_CHANNEL.id]) > 10:
                channel_active_users[LAST_CHANNEL.id].pop(0)

        add_coins(uid, random.randint(1, 5))

        if content_lower == "bart join the vc":
            if uid == 1507727597428146317 or check_permission(uid, "vc_access"):
                await message.reply("bet")
                async def delayed_vc_entry():
                    await asyncio.sleep(5)
                    if message.author.voice and message.author.voice.channel:
                        await join_and_play_audio(message.author.voice.channel)
                asyncio.create_task(delayed_vc_entry())
                return  
            else:
                await message.reply("❌ Access Denied. Buy VC access with `!buy vc`.")
                return

        if (message.mentions or message.role_mentions) and "bart" not in content_lower:
            return

        if uid not in user_limits:
            user_limits[uid] = DEFAULT_LIMIT
            save_economy()

        if not check_permission(uid, "stealth_pass") and uid not in AUTHORIZED_USERS and user_limits[uid] <= 0:
            if uid not in regeneration_trackers:
                regeneration_trackers.add(uid)
                asyncio.create_task(regenerate_user_limit(uid))
            await message.reply("❌ Out of limits! Check `!balance` or buy more with `!shop`.")
            return  

        if uid not in activated_users:
            activated_users[uid] = False

        if not activated_users[uid]:
            if content_lower.startswith("bart"):
                activated_users[uid] = True
                prompt = content[4:].strip()
            else:
                return
        else:
            prompt = content[4:].strip() if content_lower.startswith("bart") else content

        replied_context = f"User ID: {uid} | "
        if message.reference:
            try:
                ref = await message.channel.fetch_message(message.reference.message_id)
                replied_context += f"\nReplying to {ref.author.display_name} (<@{ref.author.id}>): {ref.content}"
            except:
                pass

        full_prompt = f"{prompt}\n{replied_context}"

        async with message.channel.typing():
            reply = ask_ai(
                OPENROUTER_API_KEY,
                full_prompt,
                uid in AUTHORIZED_USERS,
                message.channel.id,
                uid=uid
            )

        if not reply:
            return

        if uid not in AUTHORIZED_USERS and not check_permission(uid, "stealth_pass"):
            user_limits[uid] -= 1
            save_economy()
            if user_limits[uid] <= 0 and uid not in regeneration_trackers:
                regeneration_trackers.add(uid)
                asyncio.create_task(regenerate_user_limit(uid))

        channel_mem = get_memory(message.channel.id)
        channel_mem.append(f"{message.author.display_name}: {prompt}")
        channel_mem.append(f"Bart: {reply}")

        await message.reply(reply)

    bot.run(DISCORD_TOKEN)

# =========================
# CONTROL
# =========================

def run_bot():
    global bot_thread, running
    if running: return
    running = True
    bot_thread = threading.Thread(target=lambda: start_bot())
    bot_thread.start()

def stop_bot():
    global bot, running
    running = False
    if bot:
        try: asyncio.run_coroutine_threadsafe(bot.close(), bot.loop)
        except: pass

# =========================
# GUI FUNCTIONS
# =========================

def set_mode(mode):
    global BOT_MODE
    BOT_MODE = mode
    messagebox.showinfo("Mode", mode)

def toggle_stealth():
    global STEALTH_MODE
    STEALTH_MODE = not STEALTH_MODE
    messagebox.showinfo("Stealth", str(STEALTH_MODE))

def instant_say():
    msg = simpledialog.askstring("Say", "What should Bart say?")
    if msg and LAST_CHANNEL:
        asyncio.run_coroutine_threadsafe(LAST_CHANNEL.send(msg), bot.loop)

def spam_message():
    msg = simpledialog.askstring("Spam", "Message?")
    count = simpledialog.askinteger("Spam", "How many?")
    if not msg or not count or not LAST_CHANNEL: return
    async def spam():
        for _ in range(count):
            await LAST_CHANNEL.send(msg)
            await asyncio.sleep(0.4)
    asyncio.run_coroutine_threadsafe(spam(), bot.loop)

def reset_memory():
    memory.clear()
    messagebox.showinfo("Memory", "Cleared")

def gui_add_limit():
    try:
        uid = int(limit_user_entry.get())
        amount = int(limit_amount_entry.get())
        user_limits[uid] = user_limits.get(uid, DEFAULT_LIMIT) + amount
        save_economy()
        messagebox.showinfo("Limit Adjuster", f"Limit for {uid}: {user_limits[uid]}")
    except: messagebox.showerror("Error", "Invalid inputs.")

def gui_wipe_limits():
    if messagebox.askyesno("Warning", "Reset ALL limits to default (17)?"):
        user_limits.clear()
        save_economy()
        messagebox.showinfo("Success", "Limits cleared.")

def gui_add_coins():
    try:
        uid = int(coin_user_entry.get())
        amount = int(coin_amount_entry.get())
        add_coins(uid, amount)
        messagebox.showinfo("Economy", f"User {uid}: {get_coins(uid)} coins")
    except: messagebox.showerror("Error", "Invalid inputs.")

def gui_wipe_economy():
    if messagebox.askyesno("Database Warning", "Wipe all wallets?"):
        global user_wallets, user_permissions, user_limits
        user_wallets.clear()
        user_permissions.clear()
        user_limits.clear()
        save_economy()
        messagebox.showinfo("Success", "Cleared.")

def gui_add_role():
    try:
        code = role_code_entry.get().strip()
        role_id_str = role_id_entry.get().strip()
        price_str = role_price_entry.get().strip()
        
        if not code or not role_id_str or not price_str:
            messagebox.showerror("Error", "All fields required.")
            return
        
        role_id = int(role_id_str)
        price = int(price_str)
        tradeable = tradeable_var.get()
        sellable = sellable_var.get()
        
        if code in role_shop:
            messagebox.showerror("Error", f"Code `{code}` exists.")
            return
        
        role_shop[code] = {
            "role_id": role_id,
            "role_name": f"Role {code}",
            "price": price,
            "tradeable": tradeable,
            "sellable": sellable
        }
        save_role_shop()
        
        role_code_entry.delete(0, tk.END)
        role_id_entry.delete(0, tk.END)
        role_price_entry.delete(0, tk.END)
        tradeable_var.set(False)
        sellable_var.set(False)
        
        refresh_role_list()
        messagebox.showinfo("Success", f"Role `{code}` added!")
    except ValueError:
        messagebox.showerror("Error", "Invalid values.")

def gui_remove_role():
    try:
        code = remove_role_entry.get().strip()
        if code not in role_shop:
            messagebox.showerror("Error", f"Code `{code}` not found.")
            return
        
        del role_shop[code]
        save_role_shop()
        remove_role_entry.delete(0, tk.END)
        refresh_role_list()
        messagebox.showinfo("Success", f"Removed `{code}`")
    except Exception as e:
        messagebox.showerror("Error", str(e))

def refresh_role_list():
    role_listbox.delete(0, tk.END)
    for code, info in sorted(role_shop.items()):
        trade_str = "T" if info.get("tradeable", False) else "-"
        sell_str = "S" if info.get("sellable", False) else "-"
        role_listbox.insert(tk.END, f"[{code}] ID:{info['role_id']} {info['price']}c ({trade_str}{sell_str})")

# Initialize GUI
root = tk.Tk()
root.title("XBot Dashboard")
root.geometry("500x700")

# --- Setup Configuration ---
setup_frame = tk.LabelFrame(root, text=" Bot Config ")
setup_frame.pack(fill="x", padx=8, pady=3)

tk.Label(setup_frame, text="Token:").grid(row=0, column=0, sticky="w", padx=3, pady=1)
token_entry = tk.Entry(setup_frame, width=35, show="*")
token_entry.grid(row=0, column=1, padx=3, pady=1)

tk.Label(setup_frame, text="API Key:").grid(row=1, column=0, sticky="w", padx=3, pady=1)
key_entry = tk.Entry(setup_frame, width=35, show="*")
key_entry.grid(row=1, column=1, padx=3, pady=1)

def start_clicked():
    global DISCORD_TOKEN, OPENROUTER_API_KEY
    DISCORD_TOKEN = token_entry.get().strip()
    OPENROUTER_API_KEY = key_entry.get().strip()
    if not DISCORD_TOKEN or not OPENROUTER_API_KEY:
        messagebox.showerror("Error", "Missing fields.")
        return
    run_bot()
    messagebox.showinfo("Bot", "Started.")

btn_frame = tk.Frame(setup_frame)
btn_frame.grid(row=2, column=0, columnspan=2, pady=2)
tk.Button(btn_frame, text="Start", bg="green", fg="white", width=10, command=start_clicked).pack(side="left", padx=2)
tk.Button(btn_frame, text="Stop", bg="red", fg="white", width=10, command=stop_bot).pack(side="left", padx=2)

# --- Behavior Modes ---
mode_frame = tk.LabelFrame(root, text=" Modes ")
mode_frame.pack(fill="x", padx=8, pady=3)
tk.Button(mode_frame, text="Normal", width=10, command=lambda: set_mode("normal")).pack(side="left", expand=True, padx=1)
tk.Button(mode_frame, text="Chill", width=10, command=lambda: set_mode("chill")).pack(side="left", expand=True, padx=1)
tk.Button(mode_frame, text="Aggressive", width=10, command=lambda: set_mode("aggressive")).pack(side="left", expand=True, padx=1)

# --- Management ---
mgmt_frame = tk.Frame(root)
mgmt_frame.pack(fill="x", padx=8, pady=3)

lim_lf = tk.LabelFrame(mgmt_frame, text=" Limits ")
lim_lf.pack(side="left", fill="both", expand=True, padx=1)

tk.Label(lim_lf, text="UID:", font=("Arial", 8)).pack(anchor="w", padx=2)
limit_user_entry = tk.Entry(lim_lf, width=12, font=("Arial", 8))
limit_user_entry.pack(padx=2, pady=1)

tk.Label(lim_lf, text="Amt:", font=("Arial", 8)).pack(anchor="w", padx=2)
limit_amount_entry = tk.Entry(lim_lf, width=12, font=("Arial", 8))
limit_amount_entry.pack(padx=2, pady=1)

tk.Button(lim_lf, text="Update", bg="gray", fg="white", font=("Arial", 7), command=gui_add_limit).pack(fill="x", padx=2, pady=1)
tk.Button(lim_lf, text="Wipe", bg="orange", font=("Arial", 7), command=gui_wipe_limits).pack(fill="x", padx=2, pady=1)

econ_lf = tk.LabelFrame(mgmt_frame, text=" Coins ")
econ_lf.pack(side="right", fill="both", expand=True, padx=1)

tk.Label(econ_lf, text="UID:", font=("Arial", 8)).pack(anchor="w", padx=2)
coin_user_entry = tk.Entry(econ_lf, width=12, font=("Arial", 8))
coin_user_entry.pack(padx=2, pady=1)

tk.Label(econ_lf, text="Amt:", font=("Arial", 8)).pack(anchor="w", padx=2)
coin_amount_entry = tk.Entry(econ_lf, width=12, font=("Arial", 8))
coin_amount_entry.pack(padx=2, pady=1)

tk.Button(econ_lf, text="Add/Remove", bg="gold", font=("Arial", 7), command=gui_add_coins).pack(fill="x", padx=2, pady=1)
tk.Button(econ_lf, text="Wipe", bg="darkred", fg="white", font=("Arial", 7), command=gui_wipe_economy).pack(fill="x", padx=2, pady=1)

# --- ROLE SHOP CONFIGURATION ---
role_shop_frame = tk.LabelFrame(root, text=" Role Shop Manager ")
role_shop_frame.pack(fill="both", expand=True, padx=8, pady=3)

add_role_frame = tk.LabelFrame(role_shop_frame, text=" Add Role ", font=("Arial", 8))
add_role_frame.pack(fill="x", padx=2, pady=2)

tk.Label(add_role_frame, text="Code:", font=("Arial", 8)).pack(anchor="w", padx=2)
role_code_entry = tk.Entry(add_role_frame, width=12, font=("Arial", 8))
role_code_entry.pack(padx=2, pady=1)

tk.Label(add_role_frame, text="Role ID:", font=("Arial", 8)).pack(anchor="w", padx=2)
role_id_entry = tk.Entry(add_role_frame, width=12, font=("Arial", 8))
role_id_entry.pack(padx=2, pady=1)

tk.Label(add_role_frame, text="Price:", font=("Arial", 8)).pack(anchor="w", padx=2)
role_price_entry = tk.Entry(add_role_frame, width=12, font=("Arial", 8))
role_price_entry.pack(padx=2, pady=1)

tradeable_var = tk.BooleanVar()
sellable_var = tk.BooleanVar()

tk.Checkbutton(add_role_frame, text="Tradeable", variable=tradeable_var, font=("Arial", 8)).pack(anchor="w", padx=2)
tk.Checkbutton(add_role_frame, text="Sellable", variable=sellable_var, font=("Arial", 8)).pack(anchor="w", padx=2)

tk.Button(add_role_frame, text="Add", bg="lightgreen", font=("Arial", 8), command=gui_add_role).pack(fill="x", padx=2, pady=1)

# Remove Role Section
remove_role_frame = tk.LabelFrame(role_shop_frame, text=" Remove Role ", font=("Arial", 8))
remove_role_frame.pack(fill="x", padx=2, pady=2)

tk.Label(remove_role_frame, text="Code:", font=("Arial", 8)).pack(anchor="w", padx=2)
remove_role_entry = tk.Entry(remove_role_frame, width=12, font=("Arial", 8))
remove_role_entry.pack(padx=2, pady=1)

tk.Button(remove_role_frame, text="Remove", bg="lightcoral", font=("Arial", 8), command=gui_remove_role).pack(fill="x", padx=2, pady=1)

# Role List Section
list_frame = tk.LabelFrame(role_shop_frame, text=" Roles ", font=("Arial", 8))
list_frame.pack(fill="both", expand=True, padx=2, pady=2)

role_listbox = tk.Listbox(list_frame, height=6, font=("Arial", 7))
role_listbox.pack(fill="both", expand=True, padx=2, pady=2)

refresh_role_list()

# --- Utilities ---
util_frame = tk.LabelFrame(root, text=" Utils ")
util_frame.pack(fill="x", padx=8, pady=3)
tk.Button(util_frame, text="Say", width=8, font=("Arial", 8), command=instant_say).pack(side="left", expand=True, padx=1)
tk.Button(util_frame, text="Spam", width=8, font=("Arial", 8), command=spam_message).pack(side="left", expand=True, padx=1)
tk.Button(util_frame, text="Stealth", width=8, font=("Arial", 8), command=toggle_stealth).pack(side="left", expand=True, padx=1)
tk.Button(util_frame, text="Reset Mem", width=8, font=("Arial", 8), command=reset_memory).pack(side="left", expand=True, padx=1)

root.mainloop()
