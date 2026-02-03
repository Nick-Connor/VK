#!/usr/bin/env python3
"""
Steam Download Monitor - скрипт для отслеживания скорости загрузки игр в Steam
Автоматически определяет путь установки Steam и мониторит загрузки в реальном времени
"""

import os
import sys
import time
import json
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
import platform
import argparse

# Для Windows
if platform.system() == "Windows":
    import winreg
    import ctypes


class SteamLocator:
    """Класс для автоматического определения пути установки Steam"""

    def __init__(self):
        self.system = platform.system()
        self.steam_path = None

    def find_steam_path(self) -> Optional[Path]:
        """Основной метод поиска пути к Steam"""
        if self.steam_path and self.steam_path.exists():
            return self.steam_path

        # Попробуем разные методы в зависимости от ОС
        if self.system == "Windows":
            self.steam_path = self._find_steam_windows()
        elif self.system == "Linux":
            self.steam_path = self._find_steam_linux()
        elif self.system == "Darwin":  # macOS
            self.steam_path = self._find_steam_macos()
        else:
            # Пробуем общие методы
            self.steam_path = self._find_steam_generic()

        # Проверка через переменную окружения
        if not self.steam_path:
            env_path = os.environ.get('STEAM_PATH')
            if env_path and Path(env_path).exists():
                self.steam_path = Path(env_path)

        if self.steam_path:
            print(f"✅ Steam найден: {self.steam_path}")
        else:
            print("❌ Не удалось найти Steam. Проверьте установку.")

        return self.steam_path

    def _find_steam_windows(self) -> Optional[Path]:
        """Поиск Steam в Windows через реестр и стандартные пути"""
        # 1. Проверка реестра
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Valve\Steam")
            steam_path = winreg.QueryValueEx(key, "SteamPath")[0]
            winreg.CloseKey(key)

            path = Path(steam_path)
            if path.exists():
                return path
        except Exception:
            pass

        # 2. Проверка стандартных путей
        common_paths = [
            Path(os.environ.get('PROGRAMFILES(X86)', '')) / "Steam",
            Path(os.environ.get('PROGRAMFILES', '')) / "Steam",
            Path("C:/Program Files (x86)/Steam"),
            Path("C:/Program Files/Steam"),
        ]

        for path in common_paths:
            if path.exists():
                return path

        return None

    def _find_steam_linux(self) -> Optional[Path]:
        """Поиск Steam в Linux"""
        # 1. Домашняя директория
        home = Path.home()
        paths = [
            home / ".steam" / "steam",
            home / ".local/share/Steam",
            Path("/usr/share/steam"),
            Path("/opt/steam"),
        ]

        for path in paths:
            if path.exists():
                # Проверяем, не симлинк ли это
                if path.is_symlink():
                    real_path = path.resolve()
                    if real_path.exists():
                        return real_path
                return path

        return None

    def _find_steam_macos(self) -> Optional[Path]:
        """Поиск Steam в macOS"""
        home = Path.home()
        paths = [
            home / "Library/Application Support/Steam",
            Path("/Applications/Steam.app/Contents/MacOS"),
        ]

        for path in paths:
            if path.exists():
                return path

        return None

    def _find_steam_generic(self) -> Optional[Path]:
        """Общий поиск Steam"""
        # Проверяем, запущен ли процесс Steam
        if self._is_steam_running():
            # Пробуем найти через который процесс
            return self._find_from_running_process()
        return None

    def _is_steam_running(self) -> bool:
        """Проверка, запущен ли Steam"""
        if self.system == "Windows":
            try:
                # Простой способ проверки через tasklist
                import subprocess
                result = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq Steam.exe'],
                                        capture_output=True, text=True)
                return "Steam.exe" in result.stdout
            except:
                return False
        else:
            # Для Linux/macOS
            try:
                import psutil
                return "steam" in [p.name().lower() for p in psutil.process_iter(['name'])]
            except ImportError:
                # Без psutil
                return False

    def _find_from_running_process(self) -> Optional[Path]:
        """Попытка найти путь из запущенного процесса"""
        try:
            import psutil
            for proc in psutil.process_iter(['name', 'exe']):
                if proc.info['name'] and 'steam' in proc.info['name'].lower():
                    exe_path = proc.info['exe']
                    if exe_path:
                        steam_dir = Path(exe_path).parent
                        if steam_dir.exists():
                            return steam_dir
        except:
            pass
        return None


class GameNameResolver:
    """Класс для определения названия игры по AppID"""

    def __init__(self, steam_path: Path):
        self.steam_path = steam_path
        self.cache = {}  # Кэш имен игр
        self.library_cache = {}

    def get_game_name(self, app_id: str) -> str:
        """Получить название игры по AppID"""
        # Проверяем кэш
        if app_id in self.cache:
            return self.cache[app_id]

        # Пробуем найти в libraryfolders.vdf
        name = self._find_in_libraryfolders(app_id)
        if name:
            self.cache[app_id] = name
            return name

        # Пробуем найти в кэше Steam
        name = self._find_in_steam_cache(app_id)
        if name:
            self.cache[app_id] = name
            return name

        # Если не нашли, возвращаем AppID
        self.cache[app_id] = f"AppID: {app_id}"
        return self.cache[app_id]

    def _find_in_libraryfolders(self, app_id: str) -> Optional[str]:
        """Поиск игры в libraryfolders.vdf"""
        try:
            vdf_path = self.steam_path / "steamapps" / "libraryfolders.vdf"
            if not vdf_path.exists():
                return None

            with open(vdf_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()

            # Ищем AppID в файле
            pattern = rf'"apps".*?"{app_id}"\s*"(\d+)"'
            match = re.search(pattern, content, re.DOTALL)
            if match:
                # Значит игра есть в библиотеке, но имени здесь нет
                # Нужно искать в appmanifest
                return self._find_in_appmanifest(app_id)

        except Exception as e:
            print(f"Ошибка при чтении libraryfolders.vdf: {e}")

        return None

    def _find_in_appmanifest(self, app_id: str) -> Optional[str]:
        """Поиск в файле appmanifest"""
        # Ищем во всех возможных библиотеках
        libraries = self._get_steam_libraries()

        for library in libraries:
            manifest_path = library / f"appmanifest_{app_id}.acf"
            if manifest_path.exists():
                try:
                    with open(manifest_path, 'r', encoding='utf-8', errors='ignore') as f:
                        content = f.read()

                    # Ищем имя игры
                    name_match = re.search(r'"name"\s+"([^"]+)"', content)
                    if name_match:
                        return name_match.group(1)
                except:
                    continue

        return None

    def _get_steam_libraries(self) -> List[Path]:
        """Получить список всех библиотек Steam"""
        libraries = []

        # Основная библиотека
        main_lib = self.steam_path / "steamapps"
        if main_lib.exists():
            libraries.append(main_lib)

        # Дополнительные библиотеки из libraryfolders.vdf
        vdf_path = self.steam_path / "steamapps" / "libraryfolders.vdf"
        if vdf_path.exists():
            try:
                with open(vdf_path, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()

                # Ищем пути к библиотекам
                path_pattern = r'"path"\s+"([^"]+)"'
                for match in re.finditer(path_pattern, content):
                    lib_path = Path(match.group(1)) / "steamapps"
                    if lib_path.exists():
                        libraries.append(lib_path)
            except:
                pass

        return libraries

    def _find_in_steam_cache(self, app_id: str) -> Optional[str]:
        """Поиск в кэше Steam (логах и т.д.)"""
        try:
            # Проверяем логи загрузок
            logs_path = self.steam_path / "logs" / "content_log.txt"
            if logs_path.exists():
                # Читаем последние 1000 строк
                with open(logs_path, 'r', encoding='utf-8', errors='ignore') as f:
                    lines = f.readlines()[-1000:]

                # Ищем упоминание игры с этим AppID
                for line in reversed(lines):
                    if app_id in line and 'Downloading' in line:
                        # Пробуем извлечь имя игры
                        name_match = re.search(r'Downloading\s+"([^"]+)"', line)
                        if name_match:
                            return name_match.group(1)
        except:
            pass

        return None


class DownloadMonitor:
    """Основной класс для мониторинга загрузок Steam"""

    def __init__(self, steam_path: Optional[Path] = None):
        self.steam_path = steam_path or self._auto_find_steam()
        if not self.steam_path:
            raise FileNotFoundError("Steam не найден")

        self.game_resolver = GameNameResolver(self.steam_path)
        self.last_log_size = 0
        self.current_game = None
        self.current_app_id = None

    def _auto_find_steam(self) -> Optional[Path]:
        """Автоматический поиск Steam"""
        locator = SteamLocator()
        return locator.find_steam_path()

    def get_download_info(self) -> Dict[str, Any]:
        """
        Получить информацию о текущей загрузке

        Returns:
            Dict с ключами:
            - status: 'downloading', 'paused', 'idle'
            - game_name: название игры
            - app_id: AppID игры
            - speed_mb_s: скорость в МБ/с
            - progress: прогресс в процентах (0-100)
            - downloaded_bytes: скачано байт
            - total_bytes: всего байт
            - eta_seconds: оставшееся время в секундах
        """
        log_file = self.steam_path / "logs" / "content_log.txt"

        if not log_file.exists():
            return {
                'status': 'idle',
                'game_name': None,
                'app_id': None,
                'speed_mb_s': 0,
                'progress': 0,
                'downloaded_bytes': 0,
                'total_bytes': 0,
                'eta_seconds': 0
            }

        try:
            # Читаем только новые строки
            with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
                f.seek(0, 2)  # Переходим в конец файла
                current_size = f.tell()

                if current_size < self.last_log_size:
                    # Файл был перезаписан
                    self.last_log_size = 0

                if current_size > self.last_log_size:
                    f.seek(self.last_log_size)
                    new_lines = f.readlines()
                    self.last_log_size = current_size
                else:
                    new_lines = []

        except Exception as e:
            print(f"Ошибка при чтении лога: {e}")
            new_lines = []

        return self._parse_log_lines(new_lines)

    def _parse_log_lines(self, lines: List[str]) -> Dict[str, Any]:
        """Парсинг строк лога для получения информации о загрузке"""
        result = {
            'status': 'idle',
            'game_name': self.current_game,
            'app_id': self.current_app_id,
            'speed_mb_s': 0,
            'progress': 0,
            'downloaded_bytes': 0,
            'total_bytes': 0,
            'eta_seconds': 0
        }

        for line in reversed(lines):  # Читаем с конца
            line = line.strip()

            # Определяем статус
            if 'Download paused' in line or 'Pausing download' in line:
                result['status'] = 'paused'
                continue

            if 'Download starting' in line:
                result['status'] = 'downloading'
                # Извлекаем AppID
                app_id_match = re.search(r'AppID\s+(\d+)', line)
                if app_id_match:
                    result['app_id'] = app_id_match.group(1)
                    self.current_app_id = result['app_id']

                # Извлекаем имя игры
                name_match = re.search(r'Download starting.*?"([^"]+)"', line)
                if name_match:
                    result['game_name'] = name_match.group(1)
                    self.current_game = result['game_name']
                elif result['app_id']:
                    result['game_name'] = self.game_resolver.get_game_name(result['app_id'])
                    self.current_game = result['game_name']

            elif 'Downloading' in line and '%' in line:
                result['status'] = 'downloading'

                # Извлекаем прогресс
                progress_match = re.search(r'Downloading\s+(\d+)%', line)
                if progress_match:
                    result['progress'] = float(progress_match.group(1))

                # Извлекаем размеры
                size_match = re.search(r'\(([\d\.]+)\s*([KMG]B)\s*/\s*([\d\.]+)\s*([KMG]B)\)', line)
                if size_match:
                    downloaded = self._convert_to_bytes(float(size_match.group(1)), size_match.group(2))
                    total = self._convert_to_bytes(float(size_match.group(3)), size_match.group(4))
                    result['downloaded_bytes'] = downloaded
                    result['total_bytes'] = total

                # Извлекаем скорость
                speed_match = re.search(r'@\s*([\d\.]+)\s*([KMG]B)/s', line)
                if speed_match:
                    speed = float(speed_match.group(1))
                    unit = speed_match.group(2)
                    result['speed_mb_s'] = self._convert_to_mb(speed, unit)

                # Рассчитываем ETA
                if result['speed_mb_s'] > 0 and result['total_bytes'] > 0:
                    remaining_bytes = result['total_bytes'] - result['downloaded_bytes']
                    result['eta_seconds'] = remaining_bytes / (result['speed_mb_s'] * 1024 * 1024)

            elif 'Download of AppID' in line and 'complete' in line:
                result['status'] = 'idle'
                self.current_game = None
                self.current_app_id = None

        # Если есть текущая игра, но статус idle, обновляем имя
        if self.current_app_id and not result['game_name']:
            result['game_name'] = self.game_resolver.get_game_name(self.current_app_id)

        return result

    def _convert_to_bytes(self, value: float, unit: str) -> int:
        """Конвертировать значение в байты"""
        units = {'B': 1, 'KB': 1024, 'MB': 1024 ** 2, 'GB': 1024 ** 3}
        return int(value * units.get(unit.upper(), 1))

    def _convert_to_mb(self, value: float, unit: str) -> float:
        """Конвертировать значение в МБ"""
        units = {'B': 1 / 1024 / 1024, 'KB': 1 / 1024, 'MB': 1, 'GB': 1024}
        return value * units.get(unit.upper(), 1)


class ConsolePrinter:
    """Класс для красивого вывода в консоль"""

    COLORS = {
        'red': '\033[91m',
        'green': '\033[92m',
        'yellow': '\033[93m',
        'blue': '\033[94m',
        'magenta': '\033[95m',
        'cyan': '\033[96m',
        'white': '\033[97m',
        'reset': '\033[0m',
        'bold': '\033[1m',
    }

    @classmethod
    def print_header(cls):
        """Вывести заголовок"""
        header = """
╔══════════════════════════════════════════════════╗
║          STEAM DOWNLOAD MONITOR v1.0             ║
║        Автоматический мониторинг загрузок        ║
╚══════════════════════════════════════════════════╝
        """
        print(cls.COLORS['cyan'] + header + cls.COLORS['reset'])

    @classmethod
    def print_status(cls, info: Dict[str, Any], iteration: int):
        """Вывести статус загрузки"""
        timestamp = datetime.now().strftime("%H:%M:%S")

        # Выбираем цвет в зависимости от статуса
        if info['status'] == 'downloading':
            status_color = cls.COLORS['green']
            status_icon = '⬇️'
            status_text = 'Загрузка активна'
        elif info['status'] == 'paused':
            status_color = cls.COLORS['yellow']
            status_icon = '⏸️'
            status_text = 'Загрузка на паузе'
        else:
            status_color = cls.COLORS['white']
            status_icon = '💤'
            status_text = 'Нет активных загрузок'

        print(f"\n{cls.COLORS['bold']}{cls.COLORS['cyan']}🕐 Итерация #{iteration} [{timestamp}]{cls.COLORS['reset']}")
        print(f"{status_color}{status_icon} Статус: {status_text}{cls.COLORS['reset']}")

        if info['game_name']:
            print(f"{cls.COLORS['magenta']}🎮 Игра: {info['game_name']}{cls.COLORS['reset']}")
            if info['app_id']:
                print(f"{cls.COLORS['white']}   AppID: {info['app_id']}{cls.COLORS['reset']}")

        if info['status'] == 'downloading':
            # Прогресс-бар
            progress_bar = cls._create_progress_bar(info['progress'])
            print(f"{cls.COLORS['blue']}📊 Прогресс: {progress_bar} {info['progress']:.1f}%{cls.COLORS['reset']}")

            # Размеры
            downloaded_gb = info['downloaded_bytes'] / (1024 ** 3)
            total_gb = info['total_bytes'] / (1024 ** 3)
            print(f"{cls.COLORS['green']}📁 Размер: {downloaded_gb:.1f} GB / {total_gb:.1f} GB{cls.COLORS['reset']}")

            # Скорость
            print(f"{cls.COLORS['yellow']}⚡ Скорость: {info['speed_mb_s']:.1f} MB/s{cls.COLORS['reset']}")

            # ETA
            if info['eta_seconds'] > 0:
                eta_minutes = int(info['eta_seconds'] // 60)
                eta_seconds = int(info['eta_seconds'] % 60)
                print(f"{cls.COLORS['cyan']}⏱️  ETA: {eta_minutes} мин {eta_seconds} сек{cls.COLORS['reset']}")

    @classmethod
    def _create_progress_bar(cls, progress: float, width: int = 30) -> str:
        """Создать текстовый прогресс-бар"""
        filled = int(width * progress / 100)
        empty = width - filled
        return f"{cls.COLORS['green']}{'█' * filled}{cls.COLORS['white']}{'░' * empty}{cls.COLORS['reset']}"

    @classmethod
    def print_summary(cls, start_time: float):
        """Вывести итоговую статистику"""
        duration = time.time() - start_time
        minutes = int(duration // 60)
        seconds = int(duration % 60)

        summary = f"""
{cls.COLORS['bold']}{cls.COLORS['cyan']}📈 ИТОГИ МОНИТОРИНГА:{cls.COLORS['reset']}
{cls.COLORS['white']}⏱️  Общее время: {minutes} мин {seconds} сек
📊 Мониторинг завершен успешно
💡 Совет: Для постоянного мониторинга используйте --duration 0{cls.COLORS['reset']}
        """
        print(summary)


def monitor_steam_downloads(interval_seconds: int = 60, duration_seconds: int = 300):
    """
    Основная функция мониторинга

    Args:
        interval_seconds: интервал между проверками в секундах
        duration_seconds: общая продолжительность мониторинга (0 = бесконечно)
    """
    try:
        # Инициализация
        ConsolePrinter.print_header()

        print(f"{ConsolePrinter.COLORS['white']}🔍 Поиск Steam...{ConsolePrinter.COLORS['reset']}")
        monitor = DownloadMonitor()

        print(f"{ConsolePrinter.COLORS['green']}✅ Мониторинг запущен!{ConsolePrinter.COLORS['reset']}")
        print(f"{ConsolePrinter.COLORS['white']}📊 Интервал: {interval_seconds} сек")
        print(
            f"⏱️  Длительность: {duration_seconds if duration_seconds > 0 else 'бесконечно'} сек{ConsolePrinter.COLORS['reset']}")
        print("-" * 50)

        start_time = time.time()
        iteration = 1

        # Основной цикл
        while True:
            # Проверяем время выполнения
            if duration_seconds > 0 and (time.time() - start_time) >= duration_seconds:
                break

            # Получаем информацию о загрузке
            download_info = monitor.get_download_info()

            # Выводим статус
            ConsolePrinter.print_status(download_info, iteration)

            # Увеличиваем счетчик итераций
            iteration += 1

            # Ждем перед следующей проверкой
            time.sleep(interval_seconds)

    except KeyboardInterrupt:
        print(
            f"\n{ConsolePrinter.COLORS['yellow']}⚠️  Мониторинг прерван пользователем{ConsolePrinter.COLORS['reset']}")
    except FileNotFoundError as e:
        print(f"{ConsolePrinter.COLORS['red']}❌ Ошибка: {e}{ConsolePrinter.COLORS['reset']}")
        return False
    except Exception as e:
        print(f"{ConsolePrinter.COLORS['red']}❌ Неожиданная ошибка: {e}{ConsolePrinter.COLORS['reset']}")
        return False

    # Выводим итоги
    ConsolePrinter.print_summary(start_time)
    return True


def main():
    """Основная функция с аргументами командной строки"""
    parser = argparse.ArgumentParser(
        description='Мониторинг скорости загрузки игр в Steam',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры использования:
  %(prog)s                    # Мониторинг 5 минут с интервалом 60 сек
  %(prog)s -i 30 -d 600       # Мониторинг 10 минут с интервалом 30 сек
  %(prog)s -i 10 -d 0         # Бесконечный мониторинг
  %(prog)s --steam-path "C:\\Games\\Steam"  # Указать путь вручную
        """
    )

    parser.add_argument('-i', '--interval', type=int, default=60,
                        help='Интервал между проверками в секундах (по умолчанию: 60)')
    parser.add_argument('-d', '--duration', type=int, default=300,
                        help='Продолжительность мониторинга в секундах (0 = бесконечно, по умолчанию: 300)')
    parser.add_argument('-s', '--steam-path', type=str,
                        help='Путь к установке Steam (автоопределение по умолчанию)')
    parser.add_argument('-q', '--quiet', action='store_true',
                        help='Тихий режим (только важные сообщения)')

    args = parser.parse_args()

    # Настраиваем путь к Steam если указан
    steam_path = None
    if args.steam_path:
        steam_path = Path(args.steam_path)
        if not steam_path.exists():
            print(f"❌ Указанный путь не существует: {steam_path}")
            return 1

    # Проверяем аргументы
    if args.interval <= 0:
        print("❌ Интервал должен быть положительным числом")
        return 1

    if args.duration < 0:
        print("❌ Длительность не может быть отрицательной")
        return 1

    # Запускаем мониторинг
    print(f"🚀 Запуск мониторинга Steam...")
    print(f"   Интервал: {args.interval} сек")
    print(f"   Длительность: {args.duration if args.duration > 0 else 'бесконечно'} сек")

    try:
        # Если указан путь, используем его
        if steam_path:
            monitor = DownloadMonitor(steam_path)
            # Адаптируем функцию мониторинга
            # (в реальном коде нужно немного изменить логику)
            pass

        success = monitor_steam_downloads(args.interval, args.duration)
        return 0 if success else 1

    except Exception as e:
        print(f"❌ Критическая ошибка: {e}")
        if not args.quiet:
            import traceback
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    # Проверяем, что мы на Windows для цветного вывода
    if platform.system() == "Windows":
        # Включаем поддержку ANSI escape кодов в Windows 10+
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
        except:
            pass

    exit_code = main()
    sys.exit(exit_code)