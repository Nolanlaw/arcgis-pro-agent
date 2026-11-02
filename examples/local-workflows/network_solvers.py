"""Six native NAX solvers on a five-node hand-solvable directed network.

Reuse a native-exported schema, public network schema/travel-mode APIs, and
native insert/export cursors. No portal, credit use or public road claims.
"""
from pathlib import Path
from xml.dom import minidom
import json,datetime
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
arcpy.CheckOutExtension('Network');sr=arcpy.SpatialReference(26909)
gdb=str(out/'routing.gdb');arcpy.management.CreateFileGDB(str(out),'routing.gdb');fd=str(Path(gdb)/'transport');arcpy.management.CreateFeatureDataset(gdb,'transport',sr)
roads=str(Path(fd)/'roads');arcpy.management.CreateFeatureclass(fd,'roads','POLYLINE',spatial_reference=sr)
for n,t in [('EdgeName','TEXT'),('OneWay','TEXT'),('TravelMin','DOUBLE'),('LengthM','DOUBLE')]:arcpy.management.AddField(roads,n,t)
nodes={'A':[500000,4000000],'B':[500100,4000000],'C':[500200,4000000],'D':[500100,4000100],'E':[500200,4000100]}
with arcpy.da.InsertCursor(roads,['SHAPE@','EdgeName','OneWay','TravelMin','LengthM']) as c:
 for a,b in [('A','B'),('B','C'),('B','D'),('D','E'),('E','C')]:c.insertRow([arcpy.Polyline(arcpy.Array([arcpy.Point(*nodes[a]),arcpy.Point(*nodes[b])]),sr),a+b,'FT' if a+b=='EC' else 'B',1,100])
doc=minidom.parse(str(Path(TASK['setupRoot'])/'network_template.xml'))
def text(parent,name,value):
 element=parent.getElementsByTagName(name)[0]
 while element.firstChild:element.removeChild(element.firstChild)
 element.appendChild(doc.createTextNode(str(value)))
attrs=doc.getElementsByTagName('EvaluatedNetworkAttributes')[0];base=doc.getElementsByTagName('EvaluatedNetworkAttribute')[0]
minutes=base.cloneNode(True);text(minutes,'ID',2);text(minutes,'Name','Minutes');text(minutes,'Units','Minutes');attrs.appendChild(minutes)
restriction=base.cloneNode(True);text(restriction,'ID',3);text(restriction,'Name','OneWay');text(restriction,'Units','Unknown');text(restriction,'DataType','esriNADTBoolean');text(restriction,'UsageType','esriNAUTRestriction');attrs.appendChild(restriction)
assignments=doc.getElementsByTagName('NetworkAssignments')[0];original=list(assignments.getElementsByTagName('NetworkAssignment'))
for source in original:
 for prop in source.getElementsByTagName('PropertySetProperty'):
  if prop.getElementsByTagName('Key')[0].firstChild.nodeValue=='Expression':text(prop,'Value','!LengthM!')
 for attribute in ['Minutes','OneWay']:
  item=source.cloneNode(True);text(item,'NetworkAttributeName',attribute)
  for prop in item.getElementsByTagName('PropertySetProperty'):
   key=prop.getElementsByTagName('Key')[0].firstChild.nodeValue
   val=prop.getElementsByTagName('Value')[0]
   if attribute=='Minutes' and key=='Expression':text(prop,'Value','!TravelMin!')
   if attribute=='OneWay' and key=='ConstantValue':
    text(prop,'Value','false');val.setAttribute('xsi:type','xs:boolean')
   if attribute=='OneWay' and key=='Expression':
    direction=item.getElementsByTagName('NetworkEdgeDirection')[0].firstChild.nodeValue
    text(prop,'Value',"!OneWay! == 'TF'" if direction=='esriNEDAlongDigitized' else "!OneWay! == 'FT'")
  assignments.appendChild(item)
template=out/'routing_template.xml';template.write_bytes(doc.toxml(encoding='utf-8'))
arcpy.na.CreateNetworkDatasetFromTemplate(str(template),fd);nd=str(Path(fd)/'hand_network');arcpy.na.BuildNetwork(nd)
def mode(name,impedance):
 result=arcpy.na.TravelMode();result.name=name;result.description='Hand-solvable synthetic100m edges';result.type='OTHER';result.impedance=impedance
 result.timeAttributeName='Minutes';result.distanceAttributeName='Length';result.useHierarchy=False;result.uTurns='ALLOW_UTURNS';result.restrictions=['OneWay'];result.attributeParameters={};result.simplificationTolerance=None
 return result
time_mode=mode('Hand time','Minutes');distance_mode=mode('Hand distance','Length')
network=arcpy.nax.NetworkDataset(nd);network.updateNetworkDatasetSchema(travel_modes={'Hand time':time_mode,'Hand distance':distance_mode});del network
modes=arcpy.nax.GetTravelModes(nd)
def point(name):return arcpy.PointGeometry(arcpy.Point(*nodes[name]),sr)
def load(solver,kind,rows,fields=('Name','SHAPE@')):
 with solver.insertCursor(kind,list(fields)) as cursor:
  for row in rows:cursor.insertRow(row)
def configure(solver,mode='Hand distance'):
 solver.travelMode=modes[mode];solver.distanceUnits=arcpy.nax.DistanceUnits.Meters;solver.timeUnits=arcpy.nax.TimeUnits.Minutes
 solver.searchTolerance=1;solver.searchToleranceUnits=arcpy.nax.DistanceUnits.Meters
 return solver
results={}
def solve(name,solver,output_type):
 result=solver.solve()
 if not result.solveSucceeded:raise RuntimeError(name+': '+str(result.solverMessages(arcpy.nax.MessageSeverity.All)))
 dest=str(Path(gdb)/name);result.export(output_type,dest);results[name]={'output':dest,'fields':[f.name for f in arcpy.ListFields(dest)],'messages':str(result.solverMessages(arcpy.nax.MessageSeverity.All))};return result
r=configure(arcpy.nax.Route(nd));load(r,arcpy.nax.RouteInputDataType.Stops,[('A',point('A')),('C',point('C'))]);solve('route',r,arcpy.nax.RouteOutputDataType.Routes)
r=configure(arcpy.nax.Route(nd));load(r,arcpy.nax.RouteInputDataType.Stops,[('C',point('C')),('E',point('E'))]);solve('route_direction',r,arcpy.nax.RouteOutputDataType.Routes)
r=configure(arcpy.nax.Route(nd));load(r,arcpy.nax.RouteInputDataType.Stops,[('A',point('A')),('C',point('C'))]);load(r,arcpy.nax.RouteInputDataType.PointBarriers,[('BC blocked',arcpy.PointGeometry(arcpy.Point(500150,4000000),sr))]);solve('route_barrier',r,arcpy.nax.RouteOutputDataType.Routes)
cf=configure(arcpy.nax.ClosestFacility(nd));cf.defaultTargetFacilityCount=1
load(cf,arcpy.nax.ClosestFacilityInputDataType.Facilities,[('C',point('C')),('E',point('E'))]);load(cf,arcpy.nax.ClosestFacilityInputDataType.Incidents,[('A',point('A'))]);solve('closest',cf,arcpy.nax.ClosestFacilityOutputDataType.Routes)
od=configure(arcpy.nax.OriginDestinationCostMatrix(nd));load(od,arcpy.nax.OriginDestinationCostMatrixInputDataType.Origins,[('A',point('A')),('B',point('B'))]);load(od,arcpy.nax.OriginDestinationCostMatrixInputDataType.Destinations,[('C',point('C')),('E',point('E'))]);solve('od',od,arcpy.nax.OriginDestinationCostMatrixOutputDataType.Lines)
sa=configure(arcpy.nax.ServiceArea(nd));sa.defaultImpedanceCutoffs=[150];sa.outputType=arcpy.nax.ServiceAreaOutputType.Lines;load(sa,arcpy.nax.ServiceAreaInputDataType.Facilities,[('B',point('B'))]);solve('service_area',sa,arcpy.nax.ServiceAreaOutputDataType.Lines)
la=configure(arcpy.nax.LocationAllocation(nd));la.problemType=arcpy.nax.LocationAllocationProblemType.MinimizeImpedance;la.facilityCount=1;la.travelDirection=arcpy.nax.TravelDirection.FromFacility
load(la,arcpy.nax.LocationAllocationInputDataType.Facilities,[('B',point('B')),('C',point('C'))]);load(la,arcpy.nax.LocationAllocationInputDataType.DemandPoints,[(n,point(n)) for n in ['A','C','E']]);lr=solve('location_facilities',la,arcpy.nax.LocationAllocationOutputDataType.Facilities);lr.export(arcpy.nax.LocationAllocationOutputDataType.Lines,str(Path(gdb)/'location_lines'))
vrp=configure(arcpy.nax.VehicleRoutingProblem(nd),'Hand time');vrp.defaultDate=datetime.datetime(2024,1,1)
load(vrp,arcpy.nax.VehicleRoutingProblemInputDataType.Depots,[('A',point('A'))])
load(vrp,arcpy.nax.VehicleRoutingProblemInputDataType.Orders,[(n,point(n),'1',0) for n in ['C','E']],('Name','SHAPE@','DeliveryQuantities','ServiceTime'))
load(vrp,arcpy.nax.VehicleRoutingProblemInputDataType.Routes,[('R1','A','A','10',1,10)],('Name','StartDepotName','EndDepotName','Capacities','CostPerUnitTime','MaxOrderCount'))
vresult=solve('vrp_routes',vrp,arcpy.nax.VehicleRoutingProblemOutputDataType.Routes);vresult.export(arcpy.nax.VehicleRoutingProblemOutputDataType.Stops,str(Path(gdb)/'vrp_stops'));vresult.export(arcpy.nax.VehicleRoutingProblemOutputDataType.UnassignedStops,str(Path(gdb)/'vrp_unassigned'))
bad=configure(arcpy.nax.Route(nd));bad.ignoreInvalidLocations=False;load(bad,arcpy.nax.RouteInputDataType.Stops,[('A',point('A')),('unlocated',arcpy.PointGeometry(arcpy.Point(500500,4000500),sr))]);br=bad.solve();results['unlocated']={'solveSucceeded':br.solveSucceeded,'messages':str(br.solverMessages(arcpy.nax.MessageSeverity.All))};assert not br.solveSucceeded
manifest={'crs':26909,'nodes':nodes,'edges':['AB','BC','BD','DE','EC'],'edgeLengthM':100,'edgeTimeMin':1,'oneWay':'E→C only; C→E must detour via B,D','solverResults':results,'travelModes':{k:str(v) for k,v in modes.items()},'source':'Native CreateNetworkDataset exported schema + NetworkDataset.updateNetworkDatasetSchema and NAX solvers','sources':['https://doc.esri.com/en/arcgis-pro/latest/arcpy/network-analyst/networkdataset.html','https://doc.esri.com/en/arcgis-pro/latest/arcpy/network-analyst/travelmode.html']}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','network':nd,'solvers':list(results)};OUTPUTS=[str(out)]
