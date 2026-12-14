# showtime

**Showtime Studio** · [English guide](studio/GUIDE.en.md) · [AI prompts](studio/PROMPTS.en.md) · [Инструкция](studio/GUIDE.ru.md) · [Промпты для ИИ](studio/PROMPTS.md)

After [showtime setup](docs/install.md), run `./studio/setup.sh` followed by `./studio/start.sh` to edit a recorded demo locally.

Create app demo videos with your AI agent

[![Example: Telegram attachment menu](assets/examples/attach-menu-duck.gif)](assets/examples/attach-menu-duck.mp4)

[Full-quality video](assets/examples/attach-menu-duck.mp4)

## How it works

showtime combines instructions for your AI agent with scripts for recording and editing video.

The agent follows your scenario in iOS Simulator while the scripts record the screen and track each tap. The agent chooses where to cut. The scripts trim the recording, add the phone frame and tap indicators, and export the MP4.

## How to use

1. [Install showtime](docs/install.md).
2. Open your app project in your AI agent. For example, ask “Use `~/showtime/SKILL.md` to record how I save a note.”
3. Choose whether to show the whole phone or just the top or bottom of the screen.
4. Approve the scenario. The agent prepares, records, and checks your demo, then sends the finished MP4.

## Studio add-on (this fork)

This fork adds [`studio/`](studio/README.md): an optional post-production layer on top of the
showtime pipeline — a springy tap-zoom camera, synthesized UI sound design, a delivery audit
wrapper and a local preview gallery, exposed to agents as an MCP server (`studio/mcp_server.py`).
Run `./studio/setup.sh` and `./studio/start.sh` after installing showtime.
The gallery can render variants and compare them with the master at the same playback position.
Agents can call `doctor` to check dependencies before rendering.

## License

The Studio add-on in [`studio/`](studio/) is released under the [MIT License](studio/LICENSE). The rest of the repository comes from upstream [mishanaer/showtime](https://github.com/mishanaer/showtime), which does not state a license; its rights remain with its authors.
