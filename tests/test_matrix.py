import copy
import math

from app.services.matrix import build_matrix,haversine_m


def test_metric_and_cache_invalidation(small_snapshot):
    small_snapshot['project']['settings'] = {'matrix_mode': 'geometric'}
    first=build_matrix(small_snapshot)
    assert build_matrix(small_snapshot) is first
    a=(small_snapshot['visits'][0]['lat'],small_snapshot['visits'][0]['lng'])
    b=(small_snapshot['visits'][1]['lat'],small_snapshot['visits'][1]['lng'])
    expected=haversine_m(a,b)
    assert first['metres'][0][1]==expected
    assert first['travel'][0][1]==math.ceil(haversine_m(a,b,1.30)/1000/40*60)
    calibrated=copy.deepcopy(small_snapshot)
    calibrated['project']['settings']={'road_factor':2.0}
    changed=build_matrix(calibrated)
    assert changed['metres'][0][1] > expected
    assert changed['travel'] == first['travel']
    moved=copy.deepcopy(small_snapshot)
    moved['visits'][0]['lat']+=.01
    assert build_matrix(moved) is not first
    newer=copy.deepcopy(small_snapshot)
    newer['project']['version']+=1
    assert build_matrix(newer) is not first
    changed_depot=copy.deepcopy(small_snapshot)
    changed_depot['drivers'][0]['start_lat']=45.5
    changed_depot['drivers'][0]['start_lng']=-73.6
    assert build_matrix(changed_depot) is not first


def test_distance_known_reference():
    assert haversine_m((45,-73),(45,-73))==0
    # One degree of latitude: Earth radius 6371 km, multiplied by the calibrated 1.50 default (ADR-018).
    assert abs(haversine_m((45,-73),(46,-73))-6371000*math.pi/180*1.50)<1e-6
