from superbot import on_command, on_message


@on_command("ping")
async def ping(bot, event):
    await bot.send(event, "pong")


@on_message(priority=20)
async def echo(bot, event):
    await bot.send(event, event.message.plain_text)
