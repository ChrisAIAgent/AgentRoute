import type { CityContext, GeoProvince } from '../types';

export function resolveCity(provinces: GeoProvince[] | undefined, code: string): CityContext | null {
  if (!provinces) return null;
  for (const province of provinces) {
    const city = province.cities.find(c => c.code === code);
    if (city) return {...city, province_zh: province.name_zh, province_en: province.name_en};
  }
  return null;
}
