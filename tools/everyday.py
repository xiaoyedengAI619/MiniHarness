"""只接收用户明确提供的地名。不读取 IP、GPS 或浏览器位置。"""
from datetime import datetime
from functools import partial
from time import sleep
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import Field

from tools.registry import Arguments, ToolError


class ClockArgs(Arguments):
    timezone: str = Field(default="Asia/Shanghai", max_length=64)


def current_time(args):
    try:
        now = datetime.now(ZoneInfo(args.timezone))
    except (ValueError, ZoneInfoNotFoundError):
        raise ToolError("unknown_timezone") from None
    return {"time": now.isoformat(timespec="seconds"), "timezone": args.timezone,
            "weekday": "星期" + "一二三四五六日"[now.weekday()]}


class WeatherArgs(Arguments):
    city: str = Field(min_length=2, max_length=48, pattern=r"^[\p{L} .·'-]+$")


SKY = {
    0: "晴", 1: "大部晴朗", 2: "局部多云", 3: "阴", 45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "强毛毛雨", 56: "冻毛毛雨", 57: "强冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪", 80: "小阵雨", 81: "阵雨",
    82: "强阵雨", 85: "阵雪", 86: "强阵雪", 95: "雷暴", 96: "雷暴伴冰雹", 99: "强雷暴伴冰雹",
}


def weather_get(client, url, *, params):
    """只重试一次发生超时的只读请求，避免重复查询已成功的步骤。"""
    try:
        return client.get(url, params=params)
    except httpx.TimeoutException:
        sleep(0.5)
        return client.get(url, params=params)


def resolve(client, city):
    name = city.strip().removesuffix("市")
    if len(name) < 2 or name in {"本地", "这里", "当前位置", "我的位置", "附近"}:
        raise ToolError("city_required")
    # 部分简体地名没有中文索引，使用同一城市的罗马字名称。
    query = {"厦门": "Xiamen", "香港": "Hong Kong", "台北": "Taipei"}.get(name, name)
    response = weather_get(client, "https://geocoding-api.open-meteo.com/v1/search",
                           params={"name": query, "language": "zh", "count": 10})
    response.raise_for_status()
    matches = response.json().get("results", [])
    if not matches:
        raise ToolError("city_not_found")
    # 同名小村庄不覆盖城市。候选仍有歧义时请用户确认。
    cities = [p for p in matches if p.get("feature_code", "").startswith(("PPLA", "PPLC"))]
    choices = cities or matches
    if len(choices) > 1:
        raise ToolError("ambiguous_city")
    return choices[0]


def weather(args, *, direct=False):
    try:
        with httpx.Client(timeout=8, trust_env=not direct) as client:
            place = resolve(client, args.city)
            response = weather_get(client, "https://api.open-meteo.com/v1/forecast", params={
                "latitude": place["latitude"], "longitude": place["longitude"],
                "current": "temperature_2m,weather_code,relative_humidity_2m,wind_speed_10m",
                "timezone": "auto",
            })
            response.raise_for_status()
            body = response.json()
            data = body["current"]
            if not isinstance(data["temperature_2m"], (float, int)):
                raise ToolError("weather_unavailable")
            return {"city": place["name"], "region": place.get("admin1"), "country": place.get("country"),
                    "time": data["time"], "timezone": body["timezone"],
                    "sky": SKY.get(data["weather_code"], "天气现象未知"),
                    "temperature_c": data["temperature_2m"], "humidity_pct": data["relative_humidity_2m"],
                    "wind_kmh": data["wind_speed_10m"], "source": "Open-Meteo"}
    except (httpx.HTTPError, ImportError, ValueError, KeyError, TypeError, AttributeError):
        raise ToolError("weather_unavailable") from None


def register_everyday(registry, direct=False):
    registry.register("current_time", "查询现在的日期、时间和星期。timezone 为 IANA 时区名，默认北京时间。",
                      ClockArgs, current_time)
    registry.register("weather", "只查当前天气。city 必须使用用户提供的城市原名，缺失时先问城市。",
                      WeatherArgs, partial(weather, direct=direct))
