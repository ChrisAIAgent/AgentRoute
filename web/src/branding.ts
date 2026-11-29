export const PRODUCT_NAME = 'Foodsup Dispatch';
export const LOCAL_ENGINE_NAME = 'ChrisDispatchEngine';

export interface EngineIdentity { name: string; version: string }
export interface EngineCatalog {
  local: EngineIdentity;
  releases: {version: string; summary: string}[];
  global: EngineIdentity;
  road: {name: string; configured: boolean};
}
