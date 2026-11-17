import copy
import math

from app.services.matrix import build_matrix,haversine_m


def test_metric_and_cache_invalidation(small_snapshot):
    first=build_matrix(small_snapshot)
    assert build_matrix(small_snapshot) is first
    a=(small_snapshot['visits'][0]['lat'],small_snapshot['visits'][0]['lng'])
    b=(small_snapshot['visits'][1]['lat'],small_snapshot['visits'][1]['lng'])
    expected=haversine_m(a,b)
    assert first['metres'][0][1]==expected
    assert first['travel'][0][1]==math.ceil(expected/1000/40*60)
    moved=copy.deepcopy(small_snapshot)
    moved['visits'][0]['lat']+=.01
    assert build_matrix(moved) is not first
    newer=copy.deepcopy(small_snapshot)
    newer['project']['version']+=1
    assert build_matrix(newer) is not first
    changed_depot=copy.deepcopy(small_snapshot)
    changed_depot['drivers'][0]['start_lat']=45.5
    assert build_matrix(changed_depot) is not first


def test_distance_known_reference():
    assert haversine_m((45,-73),(45,-73))==0
    # One degree of latitude: Earth radius 6371 km, multiplied by 1.3.
    assert abs(haversine_m((45,-73),(46,-73))-6371000*math.pi/180*1.3)<1e-6
