"""Province and city registry.

city_code is a project's ownership key: a project created inside a city belongs
to that city. Depot and driver coordinates never decide ownership, so a project
may still depart from another province's warehouse.
"""
from app.errors import AppError

PROVINCES = (
    {'code': 'on', 'name_zh': '安大略省', 'name_en': 'Ontario', 'cities': ('toronto', 'ottawa')},
    {'code': 'qc', 'name_zh': '魁北克省', 'name_en': 'Quebec', 'cities': ('montreal',)},
    {'code': 'ns', 'name_zh': '新斯科舍省', 'name_en': 'Nova Scotia', 'cities': ()},
    {'code': 'nb', 'name_zh': '新不伦瑞克省', 'name_en': 'New Brunswick', 'cities': ()},
    {'code': 'mb', 'name_zh': '曼尼托巴省', 'name_en': 'Manitoba', 'cities': ()},
    {'code': 'bc', 'name_zh': '不列颠哥伦比亚省', 'name_en': 'British Columbia', 'cities': ()},
    {'code': 'pe', 'name_zh': '爱德华王子岛省', 'name_en': 'Prince Edward Island', 'cities': ()},
    {'code': 'sk', 'name_zh': '萨斯喀彻温省', 'name_en': 'Saskatchewan', 'cities': ()},
    {'code': 'ab', 'name_zh': '阿尔伯塔省', 'name_en': 'Alberta', 'cities': ()},
    {'code': 'nl', 'name_zh': '纽芬兰与拉布拉多省', 'name_en': 'Newfoundland and Labrador', 'cities': ()},
    {'code': 'yt', 'name_zh': '育空地区', 'name_en': 'Yukon', 'cities': ()},
    {'code': 'nt', 'name_zh': '西北地区', 'name_en': 'Northwest Territories', 'cities': ()},
    {'code': 'nu', 'name_zh': '努纳武特地区', 'name_en': 'Nunavut', 'cities': ()},
)

CITIES = {
    'toronto': {'code': 'toronto', 'name_zh': '多伦多', 'name_en': 'Toronto', 'province': 'on'},
    'ottawa': {'code': 'ottawa', 'name_zh': '渥太华', 'name_en': 'Ottawa', 'province': 'on',
               'depot_lat': 45.3753034, 'depot_lng': -75.670233,
               'depot_address': '2481 Kaladar Ave, Ottawa, ON K1V 8B9'},
    'montreal': {'code': 'montreal', 'name_zh': '蒙特利尔', 'name_en': 'Montreal', 'province': 'qc',
                 'depot_lat': 45.40021, 'depot_lng': -73.51757,
                 'depot_address': "25 Av. d'Inverness, Candiac, QC"},
}


def city_or_none(code):
    return CITIES.get(str(code or '').strip().lower())


def default_depot(code):
    """Return the city-level warehouse coordinate, or (None, None) if unset."""
    city = city_or_none(code)
    if city is None:
        return None, None
    return city.get('depot_lat'), city.get('depot_lng')


def require_city(code):
    city = city_or_none(code)
    if city is None:
        raise AppError(422, 'E_VALIDATION', '城市不存在或尚未开通', {'city': code})
    return city


def provinces_payload():
    return [{'code': p['code'], 'name_zh': p['name_zh'], 'name_en': p['name_en'],
             'cities': [dict(CITIES[c]) for c in p['cities']]}
            for p in PROVINCES]
