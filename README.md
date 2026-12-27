<h1 align="center"><img src="assets/hero.svg" width="100%" alt="QwenDive · 千跃"></h1>

<p align="center">
  <a href="https://huggingface.co/Qwen/Qwen4-35B-A3B-FP8"><img src="assets/model-weights.svg" height="24" alt="Hugging Face · Qwen4-35B-A3B-FP8"></a>
  <a href="https://www.bilibili.com/video/BV19vSJz9ERh"><img src="assets/bilibili.svg" height="24" alt="Bilibili Demo"></a>
  <img src="assets/lang-ru-active.svg" height="24" alt="Русский">
  <a href="README_zh.md"><img src="assets/lang-zh.svg" height="24" alt="简体中文"></a>
</p>

# QwenDive - русская версия

**QwenDive - Windows-копайлот, который можно перебивать.** Нажми `Alt+D`, обведи любую кнопку и спроси, что она делает, - объяснение появится рядом. Пока идёт задача, можно поправлять цель, говорить «стоп» или ставить следующий шаг в очередь.

Эта сборка полностью русифицирована: интерфейс, понимание русской речи, русские ответы модели и голосовой движок **GigaAM v4**. Язык переключается в трее (RU/ZH), выбор сохраняется. Китайская и английская версии сохранены полностью.

| Приёмущество | Как это работает |
| --- | --- |
| Говори, пока он работает | Распознавание идёт на устройстве (русский - GigaAM v4, 121-188 мс на фразе; китайский/английский - SenseVoice) с предиктивным заполнением середины фразы и автоматическим масштабированием до 8 параллельных лейнов вывода (`QWENDIVE_MAX_LANES`) и общим контекстом между ними (`SharedDuplexContext`) - можно задавать новые вопросы, пока другая задача выполняется. |
| Мощное управление Windows | Высокоуровневые примитивы (`click_text` через встроенный WinRT OCR, `window_op`, `browser_op`, `system_op` / `ms-settings:*`), локальный каталог приложений Пуска, динамические скиллы под каждое приложение, активация окна уровня Alt+Tab, детекция UIPI и элевация UAC в один клик. |
| Бытовые действия без модели | Windows сам обрабатывает шорткаты: запуск локальных приложений и сайтов, ввод в калькуляторе, громкость, настройки, прокрутка - за миллисекунды, локально. |
| Указывай на элемент | Qwen4 объединяет видео 1080p с деревом Windows UI Automation и пословной привязкой WinRT OCR. Видео и управление идут по отдельным WSS-соединениям на одном порту 8151. |
| Непрерывный ввод и перетаскивание | Ограниченные удержания клавиш/мыши, плавный drag, относительное движение мыши, авторазмыкание при потере фокуса, таймауты и аварийный сброс клавиш. |

## Что нового в русской версии (декабрь 2026)

Полный список изменений - в [CHANGELOG-RU.md](CHANGELOG-RU.md). Коротко:

- **Голосовой движок GigaAM v4** - русская речь распознаётся полностью локально за 121-188 мс, дословно, включая разговорные фразы. SenseVoice остаётся резервом (`QWENDIVE_ASR=gigaam|sensevoice|auto`).
- **Русские ответы модели** - языковая директива в промпте gateway: Qwen4 пишет все строки для пользователя (`speak`, `explanation`, `plan`, подписи действий) по-русски.
- **Русское понимание речи (RU NLU)** - стоп-слова («стоп», «хватит», «отмена»), подтверждения («да»/«нет»), запуск приложений, поиск, арифметика («сколько будет 2 плюс 2»), настройки Windows, шорткаты - всё локально, без обращения к модели.
- **Переключатель RU/ZH в трее** - выбор сохраняется в `~/.qwendive/settings.json`, каталог переводов - 300+ строк.
- **Исправлен цикл «Переподключение...»** - русский текст в логах ронял WebSocket-обработчик (cp1252); stdout принудительно переведён в UTF-8.
- **145 автотестов зелёные**, добавлен `tests/test_i18n.py`.

Из upstream [v0.2.0](https://github.com/SSS-Sunshine/QwenDive/releases/tag/v0.2.0): автомасштабирование 2-8 лейнов с общим контекстом, OS-интерфейс без дообучения (`click_text` через WinRT OCR, `window_op`, `browser_op`, `system_op`), надёжная активация окон, UIPI-детекция с элевацией в один клик, локальный фидбек-харнесс.

## Производительность

В тестах проекта распознавание занимало **80-240 мс** на CPU ноутбука; тёплый шаг планирования на 1080p - **550-1100 мс** на двух RTX 4090. В этой сборке русский голос (GigaAM v4) замерен на живом микрофоне: **121-188 мс** на фразу (Ryzen 5 7500F, ядро CPU). Это измерения отдельных этапов - сеть и сложность задачи тоже влияют на время ответа.

## Быстрый старт

Клонируй репозиторий на обеих машинах и выполняй шаги из корня проекта (Python 3.10-3.12).

```bash
git clone https://github.com/shhuzen/QwenDive-RU.git
cd QwenDive-RU
```

### Сервер (Linux)

Отдельно установи vLLM, совместимый с Qwen4. По умолчанию веса грузятся с [Hugging Face](https://huggingface.co/Qwen/Qwen4-35B-A3B-FP8); для локальной копии задай `MODEL_PATH`.

```bash
cp .env.example .env
# Задай надёжный случайный QWENDIVE_TOKEN в .env
pip install -r requirements-server.txt
./server/scripts/serve_qwen4_vlm.sh 0,1 8145 2 32768
# Gateway - во втором терминале из корня репозитория
./server/scripts/start_gateway.sh 8151 0.0.0.0
```

### Windows 10 / 11 · PowerShell

```powershell
Copy-Item .env.example .env
# В .env замени YOUR_SERVER_HOST и задай тот же QWENDIVE_TOKEN
# Для локальной модели: QWENDIVE_VLLM_URL=http://127.0.0.1:1234/v1
pip install -r requirements-client.txt
winget install Gyan.FFmpeg
python scripts/download_models.py
.\client\start_qwendive.bat
```

Для русской сборки добавь в `.env`: `QWENDIVE_LANG=ru`, `QWENDIVE_ASR=gigaam`, путь к модели GigaAM в `QWENDIVE_GIGAAM_MODEL`.

Клик по иконке в трее - пробуждение/сон. Правый клик - настройки прослушивания и подтверждений, переключение языка RU/ZH. `Esc` - убрать аннотации или остановить действие; уведи курсор в левый верхний угол - стоп.

## Благодарности

Qwen · vLLM · XGrammar · GigaAM (Сбер) · sherpa-onnx · SenseVoice · Silero VAD · 3D-Speaker · OpenAI Skydive · MiniSkydive · OpenSkydive · FlashCUA · Agent S2 · StructAgent

## Star History

<a href="https://star-history.com/#SSS-Sunshine/QwenDive&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=SSS-Sunshine/QwenDive&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=SSS-Sunshine/QwenDive&type=Date" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=SSS-Sunshine/QwenDive&type=Date" />
  </picture>
</a>
