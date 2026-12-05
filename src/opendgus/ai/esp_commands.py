"""Local, direct-on-chat ESP commands. These are not callable by language models."""
import re
import struct
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from ..codegen import esp_bridge
from ..device import esp_network as net
from ..device.esp_provision import PORT
from ..tools.core import SESSION

CHIP = {"esp32s3_zero": "esp32s3", "esp32c3_super_mini": "esp32c3"}
COMMAND = re.compile(r"/esp-(usb|ota) +(esp32s3_zero|esp32c3_super_mini) +(\S+)", re.ASCII)
USAGE = "Команда: /esp-usb esp32s3_zero COM5 или /esp-ota esp32s3_zero 192.168.50.20"


def _run(command, *args):
    r = subprocess.run([*command, *map(str, args)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=90)
    if r.returncode:
        raise ValueError("Ошибка esptool: " + "\n".join((r.stdout+"\n"+r.stderr).strip().splitlines()[-5:]))
    return r.stdout


def validate_layout(data):
    # Refuse unfamiliar flash layouts instead of overwriting adjacent partitions.
    layout = {}
    for i in range(0, len(data)-31, 32):
        magic, typ, sub, start, size, _, flags = struct.unpack_from("<HBBII16sI", data, i)
        if magic != 0x50AA:
            break
        layout[typ, sub] = start, size, flags
    expected = {(1,2):(0x9000,0x5000,0), (1,0):(0xe000,0x2000,0),
                (0,0x10):(0x10000,0x140000,0), (0,0x11):(0x150000,0x140000,0)}
    if any(layout.get(k) != v for k,v in expected.items()):
        raise ValueError("Разметка ESP отличается от ожидаемой. Запись не начата.")


def flash_usb(chip, port, image, check):
    home = Path.home()/".platformio"
    python = home/"penv/Scripts/python.exe"
    if not python.is_file():
        python = home/"penv/bin/python"
    writer = home/"packages/tool-esptoolpy/esptool.py"
    selector = home/"packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin"
    if not (python.is_file() and writer.is_file() and selector.is_file() and selector.stat().st_size == 8192):
        raise ValueError("Не найдены esptool или загрузочный файл установленного PlatformIO.")
    command = [str(python), str(writer), "--chip", chip, "--port", port]
    with TemporaryDirectory(prefix="opendgus-read-layout-") as d:
        table = Path(d)/"table.bin"
        _run(command, "read_flash", "0x8000", "0xC00", table)
        validate_layout(table.read_bytes())
        check()
        log = _run(command, "--baud", 460800, "write_flash", "--flash_size", "4MB",
                   "0x10000", image, "0xE000", selector)
        if log.count("Hash of data verified") < 2:
            raise ValueError("esptool не подтвердил обе контрольные суммы.")
    return "ESP прошита по USB, контрольные суммы совпали. Перезапуск запрошен; работу новой программы ещё не проверял."


def flash_ota(chip, host, image, emit):
    net.upload_ota(host, chip, image, lambda *a, **kw: None)
    emit({"type": "text", "delta": "ESP приняла образ OTA. Проверяю связь после перезапуска.\n"})
    time.sleep(2)
    for _ in range(3):
        try:
            with net.EspBridge(host) as bridge:
                if bridge.info().get("chip") == chip:
                    return "OTA завершено. ESP снова отвечает; DWIN не прошивался."
        except (net.EspNetworkError, OSError):
            time.sleep(1)
    return "ESP приняла образ OTA, но после перезапуска не ответила. Не повторяй загрузку вслепую."


def run_command(text, session, emit):
    text = text.strip()
    if not text.startswith(("/esp-usb", "/esp-ota")):
        return False
    m = COMMAND.fullmatch(text)
    if not m:
        raise ValueError(USAGE)
    route, board, target = m.groups()
    chip = CHIP[board]
    if route == "usb":
        if not PORT.fullmatch(target):
            raise ValueError("Укажи точный USB-порт платы.")
    else:
        target = net.private_host(target)
        if target not in net.list_paired_hosts():
            raise ValueError("Сначала привяжи ESP к редактору.")
    project = SESSION.require().resolve()
    emit({"type": "text", "delta": f"Собираю прошивку проекта {project.name} для {board}.\n"})
    try:
        result = esp_bridge.compile_bridge(project, board)
        if not result["ok"]:
            raise ValueError("Сборка не прошла, ничего не прошито.\n"+result["output"][-1800:])
        session.check()
        if SESSION.require().resolve() != project:
            raise ValueError("Проект изменился во время сборки. Запись отменена.")
        built = (project/result["image"]).resolve()
        if esp_bridge.root_for(project, board) not in built.parents:
            raise ValueError("Образ должен быть в каталоге сборки этой платы.")
        with TemporaryDirectory(prefix="opendgus-esp-image-") as d:
            candidate = Path(d)/"firmware.bin"
            if not 36 <= built.stat().st_size <= 0x140000:
                raise ValueError("Неверный размер приложения для флеша ESP.")
            data = built.read_bytes()
            net.validate_ota_header(data[:36], chip)
            candidate.write_bytes(data)
            session.check()
            if route == "usb":
                result_text = flash_usb(chip, target, candidate, session.check)
            else:
                result_text = flash_ota(chip, target, candidate, emit)
    except subprocess.TimeoutExpired as e:
        raise ValueError("Операция ESP не завершилась вовремя. Проверь, отвечает ли плата, прежде чем повторять.") from e
    emit({"type": "text", "delta": result_text})
    emit({"type": "done", "stop_reason": "stop"})
    return True
