"""Independent literal interval checks and an analytic circular-arc reference."""
from pathlib import Path
import math
import json

root = Path(TASK['inputRoot']).resolve()
gdb = root/'borehole_logs.gdb'

def rows(name, fields):
    return list(arcpy.da.SearchCursor(str(gdb/name), fields))

def position(md):
    # Both 14m survey spans turn by 15 degrees in the same NE vertical plane.
    k = math.pi/168.0
    offset = (1.0-math.cos(k*md))/(k*math.sqrt(2.0))
    return 500000+offset, 4000000+offset, 200-math.sin(k*md)/k

def check_geometry(geometry, first_m, last_m):
    definition = json.loads(geometry.JSON)
    assert definition.get('hasZ') and definition.get('hasM')
    points = [p for part in geometry for p in part if p is not None]
    assert math.isclose(points[0].M,first_m,abs_tol=1e-4) and math.isclose(points[-1].M,last_m,abs_tol=1e-4)
    assert all(b.M>a.M for a,b in zip(points,points[1:]))
    for p in points:
        expected = position(p.M)
        assert max(abs(a-b) for a,b in zip((p.X,p.Y,p.Z),expected))<0.002, 'Trace differs from independent circular arc'

trace, max_md, length_2d, length_3d = rows('traces',['SHAPE@','max_depth','plan_length_2d','sampled_length_3d'])[0]
check_geometry(trace,0,28)
assert max_md==28 and 28-0.002<length_3d<28
assert 7<length_2d<8 and length_3d>length_2d
cuts = [0,4,6,7.2,10,12,13,14,16,18,22,23,24,27,28]
segments = sorted(rows('segmented_intervals',['from_m','to_m','length_m','lithology','assay_sample_id','assay_au_ppm','is_screen','screen_id','below_water_table','from_tvd','to_tvd','SHAPE@']))
assert [(r[0],r[1]) for r in segments] == list(zip(cuts,cuts[1:]))
assert math.isclose(sum(r[2] for r in segments),28)
for f,t,length,lith,sample,grade,is_screen,screen,below,ftvd,ttvd,geometry in segments:
    mid=(f+t)/2
    expected_lith='Overburden' if mid<6 else 'Sandstone' if mid<14 else 'Shale' if mid<22 else 'Basalt'
    assert lith==expected_lith
    expected_grade=2 if mid<4 else 8 if mid<10 else None if mid<13 else 5 if mid<18 else None if mid<23 else 4
    assert grade==expected_grade
    if 10<=mid<13:
        assert sample is None, 'Unsampled gap must remain distinct from explicit missing assay'
    if 18<=mid<23:
        assert sample=='SMP-04' and grade is None
    expected_screen='SCR-01' if 12<=mid<16 else 'SCR-02' if 24<=mid<27 else None
    assert bool(is_screen)==(expected_screen is not None) and screen==expected_screen
    assert bool(below)==(mid>=7.2)
    assert math.isclose(ftvd,200-position(f)[2],abs_tol=1e-8) and math.isclose(ttvd,200-position(t)[2],abs_tol=1e-8)
    check_geometry(geometry,f,t)
composites=sorted(rows('composites_5m',['bin_index','from_m','to_m','valid_support','gap_length','missing_length','composite_grade','nominal_coverage_ratio','actual_coverage_ratio','is_full_coverage','is_partial_end','SHAPE@']))
expected=[(0,0,5,5,0,0,3.2,1,1,1,0),(1,5,10,5,0,0,8,1,1,1,0),(2,10,15,2,3,0,5,0.4,0.4,0,0),(3,15,20,3,0,2,5,0.6,0.6,0,0),(4,20,25,2,0,3,4,0.4,0.4,0,0),(5,25,28,3,0,0,4,0.6,1,1,1)]
assert len(composites)==6
for actual,want in zip(composites,expected):
    assert all(math.isclose(a,b,abs_tol=1e-8) for a,b in zip(actual[:-1],want))
    check_geometry(actual[-1],want[1],want[2])
assert [(a,b,c) for a,b,c in rows('raw_assays',['from_m','to_m','au_ppm'])] == [(0,4,2),(4,10,8),(13,18,5),(18,23,None),(23,28,4)]
assert sorted(rows('raw_screens',['from_m','to_m'])) == [(12,16),(24,27)]
for f,t,geometry in rows('screen_intervals',['from_m','to_m','SHAPE@']):
    check_geometry(geometry,f,t)
water=rows('water_levels',['measured_depth_m','tvd_m','elevation_z'])
assert sorted(r[0] for r in water)==[7.2,8.5]
for md,tvd,elevation in water:
    assert math.isclose(elevation,position(md)[2],abs_tol=1e-8) and math.isclose(tvd,200-elevation,abs_tol=1e-8)
continuous=rows('continuous_logs',['depth_m','gamma_api','resistivity_ohm_m','caliper_mm','sensor_status','SHAPE@'])
assert len(continuous)==27 and {r[0] for r in continuous}==set(range(1,28))
for md,gamma,resistivity,caliper,status,geometry in continuous:
    point=geometry.firstPoint
    assert math.isclose(point.M,md,abs_tol=1e-4)
    assert max(abs(a-b) for a,b in zip((point.X,point.Y,point.Z),position(md)))<0.002
    if md==18:
        assert gamma is None and resistivity is None and caliper is None and status=='DROPOUT_MISSING'
    else:
        assert gamma is not None and resistivity is not None and caliper==114.3 and status=='VALID'
RESULT={'status':'passed','segments':14,'composites':6,'firstCompositeGrade':3.2,'missingAndUnsampledDistinct':True,'finalBinNominalCoverage':0.6,'finalBinActualCoverage':1.0,'screens':2,'continuousSamples':27,'dropoutPreserved':True,'XYZMAnalyticArcVerified':True,'measuredDepth':28,'sampledLength3D':length_3d,'planLength2D':length_2d,'independentReopen':True}
OUTPUTS=[]
