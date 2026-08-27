#!/usr/bin/env python3
"""
客户监控配置加载器（v2.1.0 新增，客户清单参数化）

读取 config/customers.json，供 hooks 插件共享。配置文件不存在或损坏时
回退到内置默认值（向后兼容，不抛异常）。

配置项：
- customers:            监控客户清单（用于 format_card 统计）
- brand_aliases:        URL 内容匹配用品牌别名（url_validator）
- company_brand_aliases: 去重实体排除用公司自有品牌（dedup）
- brand_blacklist:      品牌混淆黑名单（brand_blacklist / info_accuracy）
- cities / venues / event_words: 地点锚点提取（dedup）
- known_products:       已知产品名表（dedup 实体提取）

别的团队使用：直接改 config/customers.json，不要改代码。
"""

import json
import os
from typing import Any, Dict

_CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "customers.json")

# 内置默认值（配置文件缺失时的兜底，保持原行为）
_DEFAULTS: Dict[str, Any] = {
    "customers": [
        "拓竹科技", "和生创新", "雷鸟网络", "深圳出版集团", "福建电子信息集团", "感臻智能",
        "唯迹科技", "相当顺科技", "千分一智能", "零壹创新", "高驰运动", "疆海科技",
        "多科电子", "逸文科技", "汉阳科技", "信诚创新", "速境生活", "摩米士",
        "博坦智能", "德声实业", "未知星球", "妙动科技", "快造科技", "智能派科技",
        "云米电器", "凯迪仕", "机智连接", "双鹰玩具",
    ],
    "brand_aliases": {
        "唯迹科技": ["唯迹", "Ulanzi", "优篮子", "ulanzi"],
        "凯迪仕": ["凯迪仕", "kaadas", "KAADAS"],
        "拓竹科技": ["拓竹", "Bambu", "bambu"],
        "快造科技": ["快造", "Snapmaker", "snapmaker"],
        "雷鸟网络": ["雷鸟", "TCL", "Rayneo", "rayneo"],
        "汉阳科技": ["汉阳", "Yarbo", "yarbo"],
        "云米电器": ["云米", "VIOMI", "viomi"],
        "逸文科技": ["逸文", "Even", "even"],
        "零壹创新": ["零壹", "PITAKA", "pitaka"],
        "高驰运动": ["高驰", "COROS", "coros"],
        "疆海科技": ["疆海", "Zendure", "zendure"],
        "博坦智能": ["博坦", "Potensic", "potensic"],
        "摩米士": ["摩米士", "MOMAX", "momax"],
        "机智连接": ["机智连接", "PLAUD", "plaud"],
        "未知星球": ["未知星球", "Liberlive", "liberlive"],
        "智能派科技": ["智能派", "ELEGOO", "elegoo", "爱乐酷"],
        "双鹰玩具": ["双鹰", "DoubleE", "Double E", "咔搭", "CaDA", "cada", "双鹰玩具"],
        "速境生活": ["速境", "Speediance", "speediance"],
        "感臻智能": ["感臻", "gencent"],
        "和生创新": ["和生", "hesheng"],
        "信诚创新": ["信诚", "xincheng"],
        "多科电子": ["多科", "duoke", "Blackview", "blackview"],
        "德声实业": ["德声", "西伯利亚", "Siberia"],
        "妙动科技": ["妙动", "Mondo", "mondo"],
        "千分一智能": ["千分一", "qianfenyi"],
        "深圳出版集团": ["深圳出版"],
        "福建电子信息集团": ["福建电子信息", "福建省电子信息"],
        "相当顺科技": ["相当顺", "小安克"],
    },
    "company_brand_aliases": {
        "高驰运动": ["coros"],
        "机智连接": ["plaud"],
        "快造科技": ["snapmaker"],
        "疆海科技": ["zendure", "solarflow", "superbase"],
        "拓竹科技": ["bambu", "bambulab"],
        "汉阳科技": ["yarbo"],
        "唯迹科技": ["ulazi", "joby", "falcam"],
        "感臻智能": ["seirobotics", "homatics"],
        "雷鸟网络": ["rayneo"],
        "高驰": ["coros"],
    },
    "brand_blacklist": {
        "信诚创新": ["倍思", "Baseus", "baseus"],
        "相当顺": ["倍思", "Baseus", "baseus"],
    },
    "cities": [
        "北京", "上海", "广州", "深圳", "杭州", "成都", "重庆", "武汉", "南京", "苏州",
        "西安", "天津", "长沙", "郑州", "东莞", "佛山", "宁波", "青岛", "沈阳", "合肥",
        "昆明", "大连", "厦门", "济南", "福州", "无锡", "常州", "温州", "珠海", "中山",
        "惠州", "太原", "石家庄", "哈尔滨", "长春", "南昌", "贵阳", "南宁", "海口",
    ],
    "venues": [
        "万象城", "万象汇", "太古里", "大悦城", "万达", "吾悦广场", "银泰", "印象城",
        "龙湖天街", "SKP", "IFC", "K11", "合生汇", "环球港", "正佳广场", "天河城",
        "海岸城", "益田假日", "壹方城", "COCO Park", "卓悦中心", "深业上城",
        "山姆会员店", "山姆", "苹果授权店", "京东之家", "苏宁易购", "国美",
        "盒马", "Costco", "开市客",
    ],
    "event_words": ["首店", "开业", "落地", "入驻", "旗舰店", "体验店", "授权店", "快闪店", "概念店", "门店"],
    "known_products": [
        "MakerWorld", "Luna", "Ultra", "Insta360", "影石",
        "Snapmaker", "Yarbo", "PITAKA", "COROS", "Zendure",
        "PLAUD", "LiberLive", "ELEGOO", "CaDA", "ATOM", "Beni",
        "X2D", "H2D", "A2L",
        "PACE", "NOMAD", "APEX", "SuperBase",
    ],
}

_cache: Dict[str, Any] = {}


def load_customer_config() -> Dict[str, Any]:
    """加载客户配置（带缓存）。配置文件缺失/损坏 → 返回内置默认。"""
    if "config" in _cache:
        return _cache["config"]

    cfg = {}
    try:
        if os.path.exists(_CONFIG_PATH):
            with open(_CONFIG_PATH, encoding="utf-8") as f:
                cfg = json.load(f)
    except Exception:
        cfg = {}

    merged = dict(_DEFAULTS)
    merged.update({k: v for k, v in cfg.items() if v is not None})
    _cache["config"] = merged
    return merged


def get(key: str, default: Any = None) -> Any:
    """获取配置项（缺省回退内置默认）"""
    return load_customer_config().get(key, default)
