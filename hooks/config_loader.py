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
        "星澜智造", "澄禾创新", "岚镜网络", "南湾出版集团", "东岚电子信息集团", "栖光智能",
        "青迹科技", "顺风匣科技", "毫厘智造", "零界创新", "迅衡运动", "澜储科技",
        "北岩电子", "澄页科技", "原野科技", "澄光创新", "律动生活", "摩衡士",
        "远航智能", "北声实业", "星弦星球", "跃动科技", "迅造科技", "智派科技",
        "云禾电器", "钥安仕", "听澜连接", "双隼玩具",
    ],
    "brand_aliases": {
        "青迹科技": ["青迹", "Qingji", "青篮子", "qingji"],
        "钥安仕": ["钥安仕", "yueans", "YUEANS"],
        "星澜智造": ["星澜", "Xinglan", "xinglan"],
        "迅造科技": ["迅造", "XunzaoPro", "xunzaopro"],
        "岚镜网络": ["岚镜", "Lanjing", "lanjing"],
        "原野科技": ["原野", "Yuanbo", "yuanbo"],
        "云禾电器": ["云禾", "YUNHE", "yunhe"],
        "澄页科技": ["澄页", "Chengye", "chengye"],
        "零界创新": ["零界", "LUMORA", "lumora"],
        "迅衡运动": ["迅衡", "XUNHE", "xunhe"],
        "澜储科技": ["澜储", "Lanstor", "lanstor"],
        "远航智能": ["远航", "Yuanhang", "yuanhang"],
        "摩衡士": ["摩衡士", "MOHENG", "moheng"],
        "听澜连接": ["听澜连接", "TINGL", "tingl"],
        "星弦星球": ["星弦星球", "XingxianX", "xingxianx"],
        "智派科技": ["智派", "ZHIPAI", "zhipai", "乐造盒"],
        "双隼玩具": ["双隼", "Sunbird", "Sun Bird", "隼搭", "SUND", "sund", "双隼玩具"],
        "律动生活": ["律动", "LyudongFit", "lyudongfit"],
        "栖光智能": ["栖光", "qiguang"],
        "澄禾创新": ["澄禾", "chenghe"],
        "澄光创新": ["澄光", "guangxin"],
        "北岩电子": ["北岩", "beiyx", "Beiyan", "beiyan"],
        "北声实业": ["北声", "北境音", "Beishen"],
        "跃动科技": ["跃动", "Yuedo", "yuedo"],
        "毫厘智造": ["毫厘", "haolizhi"],
        "南湾出版集团": ["南湾出版"],
        "东岚电子信息集团": ["东岚电子信息", "东岚电子集团"],
        "顺风匣科技": ["顺风匣", "小匣充"],
    },
    "company_brand_aliases": {
        "迅衡运动": ["xunhe"],
        "听澜连接": ["tingl"],
        "迅造科技": ["xunzaopro"],
        "澜储科技": ["lanstor", "lanflow9", "lanbase9"],
        "星澜智造": ["xinglan", "xinglanlab"],
        "原野科技": ["yuanbo"],
        "青迹科技": ["qingz", "qoby", "qincam"],
        "栖光智能": ["qiboticsdemo", "qioptics"],
        "岚镜网络": ["lanjing"],
        "迅衡": ["xunhe"],
    },
    "brand_blacklist": {
        "澄光创新": ["澄光电", "Lumigear", "lumigear"],
        "顺风匣": ["澄光电", "Lumigear", "lumigear"],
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
        "XingworldX", "Yinghe36", "影核", "XunzaoPro", "Yuanbo", "LUMORA", "XUNHE", "Lanstor", "TINGL", "XingxianX", "ZHIPAI", "SUND", "XL2", "XL7", "XL9", "XH1", "XH2", "XH3", "LanBase",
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
