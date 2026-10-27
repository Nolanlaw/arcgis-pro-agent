"""Template-driven native ArcPy map-book production, using saved file inputs."""
import json
import math
from pathlib import Path

from drillholes import dataset_digest, load_admitted, resolve_safe_path, sha, write_json


def validate_pages(pages, known_holes):
    ids = [page["id"] for page in pages]
    if not pages or len(set(ids)) != len(ids):
        raise ValueError("PAGE_ID: unique nonempty page IDs required")
    for page in pages:
        if "holeIds" in page and (not page["holeIds"] or not set(page["holeIds"]).issubset(known_holes)):
            raise ValueError("PAGE_SELECTION: empty or unknown hole IDs; never expand to all holes")


def scale_distance(scale, page_width_cm=3):
    target = scale * page_width_cm / 100
    exponent = 10 ** math.floor(math.log10(target))
    return max(v * exponent for v in (1, 2, 5) if v * exponent <= target)


def style_layer(layer, color, width):
    symbology = layer.symbology
    symbology.updateRenderer("SimpleRenderer")
    symbology.renderer.symbol.color = {"RGB": color}
    # ArcPy Symbol.size is point size AND line width. An unsupported .width
    # assignment is silently ignored, leaving saved lines at the default 1 pt.
    symbology.renderer.symbol.size = width
    layer.symbology = symbology


def section_annotations(arcpy,project,layout,frame,display,length,zmin,zmax):
    """Place numeric axes and unit IDs using the actual saved map-frame extent."""
    frame.setAnchor('BOTTOM_LEFT_CORNER');extent=frame.camera.getExtent()
    x0,y0=frame.elementPositionX,frame.elementPositionY;w,h=frame.elementWidth,frame.elementHeight
    def page_xy(x,y):return x0+(x-extent.XMin)/(extent.XMax-extent.XMin)*w,y0+(y-extent.YMin)/(extent.YMax-extent.YMin)*h
    def text(name,value,x,y,anchor,size=8):
        element=project.createTextElement(layout,arcpy.Point(x,y),'POINT',value,size,'Arial','Regular',name=name);element.setAnchor(anchor);element.elementPositionX=x;element.elementPositionY=y;return element
    for index in range(5):
        station=length*index/4;z=zmin+(zmax-zmin)*index/4
        x,_=page_xy(station,zmin);_,y=page_xy(0,z)
        text('Generated station tick '+str(index),f'{station:g}',x,y0-.12,'TOP_MID_POINT')
        text('Generated elevation tick '+str(index),f'{z:g}',x0-.12,y,'RIGHT_MID_POINT')
    text('Generated station axis','Station (m)',x0+w/2,y0-.65,'TOP_MID_POINT')
    ylabel=text('Generated elevation axis','Elevation (m)',x0-.65,y0+h/2,'CENTER_POINT');ylabel.elementRotation=90
    for shape,unit in arcpy.da.SearchCursor(display,['SHAPE@','unit_id']):
        point=shape.labelPoint;x,y=page_xy(point.X,point.Y)
        label=text('Generated unit label '+str(unit),str(unit),x,y,'CENTER_POINT',10)
        definition=label.getDefinition('V3');symbol=definition.graphic.symbol.symbol
        fill=arcpy.cim.CreateCIMObjectFromClassName('CIMSolidFill','V3');fill.color=arcpy.cim.CreateCIMObjectFromClassName('CIMRGBColor','V3');fill.color.values=[255,255,255,100]
        symbol.haloSymbol=arcpy.cim.CreateCIMObjectFromClassName('CIMPolygonSymbol','V3');symbol.haloSymbol.symbolLayers=[fill];symbol.haloSize=1
        label.setDefinition(definition)


def section_book(arcpy,root,request):
    """Reuse a saved layout and native exports for a batch of geological slices."""
    from model_section import build_model_section
    root=Path(root).resolve();source=resolve_safe_path(root,request['projectPath']);source_hash=sha(source)
    ids=[p['id'] for p in request['pages']]
    if len(ids)!=len(set(ids)):raise ValueError('PAGE_ID: unique section page IDs required')
    original=arcpy.mp.ArcGISProject(str(source));layouts=original.listLayouts(request['layoutName'])
    if len(layouts)!=1 or len(layouts[0].listElements('MAPFRAME_ELEMENT',request['mapFrameName']))!=1:raise ValueError('Exact unique source layout and map frame required')
    names={e.name for e in layouts[0].listElements('TEXT_ELEMENT')}
    if any(set(p.get('texts',{}))-names for p in request['pages']):raise ValueError('Unknown template text target')
    output=resolve_safe_path(root,request['outputPath'],must_exist=False);output.mkdir(parents=True,exist_ok=False)
    target=output/'section_atlas.aprx';original.saveACopy(str(target));del original
    project=arcpy.mp.ArcGISProject(str(target));base=project.listLayouts(request['layoutName'])[0];pages=[]
    model_meta=json.loads(resolve_safe_path(root,request['modelPath']).read_text(encoding='utf-8'))
    palette=[[50,95,155,100],[66,142,109,100],[209,167,103,100],[164,111,145,100],[121,155,169,100]]
    for page in request['pages']:
        sliced=build_model_section(arcpy,root,{'modelPath':request['modelPath'],'outputPath':str(output/('data_'+page['id'])),'start':page['start'],'end':page['end'],'samples':page.get('samples',100)})['modelSection']
        layout=project.copyItem(base,'SECTION_'+page['id']);map_=project.createMap('SECTION_'+page['id'],'MAP')
        for layer in list(map_.listLayers()):map_.removeLayer(layer)
        # Pro maps require a defined display CRS. The section feature class
        # retains Unknown CRS: this metre canvas is for a Cartesian diagram,
        # never a geographic location. PDF georeferencing is disabled below.
        map_.spatialReference=arcpy.SpatialReference(3857)
        display=str(Path(sliced['dataset']).with_name('display_units'))
        arcpy.management.Dissolve(sliced['dataset'],display,['unit_id','series_name','scalar_unit'])
        sliced['displayDataset']=display;sliced['displayCount']=int(arcpy.management.GetCount(display)[0])
        layer=map_.addDataFromPath(display);layer.name='Geological units'
        sym=layer.symbology;sym.updateRenderer('UniqueValueRenderer');sym.renderer.fields=['unit_id']
        classes={str(c['id']):c for c in sliced['classes']}
        for group in sym.renderer.groups:
            for item in group.items:
                unit=classes[str(item.values[0][0])];item.label=str(unit['id'])+' '+unit['name'];item.symbol.color={'RGB':palette[list(classes).index(str(unit['id']))%len(palette)]}
                item.symbol.outlineColor={'RGB':[0,0,0,100]};item.symbol.outlineWidth=.35
        layer.symbology=sym
        frame=layout.listElements('MAPFRAME_ELEMENT',request['mapFrameName'])[0];frame.map=map_
        length=math.dist(page['start'],page['end']);zmin,zmax=model_meta['bounds'][0][2],model_meta['bounds'][1][2]
        frame.camera.setExtent(arcpy.Extent(0,zmin,length,zmax));frame.camera.scale*=1.08;map_.defaultCamera=frame.camera
        section_annotations(arcpy,project,layout,frame,display,length,zmin,zmax)
        texts={e.name:e for e in layout.listElements('TEXT_ELEMENT')}
        for name,value in page.get('texts',{}).items():texts[name].text=value
        if 'Limit notes' in texts:texts['Limit notes'].text+='\nWhite: excluded / no model data.'
        if 'Scale' in texts:texts['Scale'].text='Station / elevation, metres; vertical exaggeration 1'
        if 'Scale bar endpoint' in texts:texts['Scale bar endpoint'].text=''
        if 'Coordinate frame' in texts:texts['Coordinate frame'].text='Local station/elevation only | Source data EPSG '+str(sliced['sourceCoordinateMetadata']['wkid'])+' | '+sliced['sourceCoordinateMetadata']['verticalDatum']
        legends=layout.listElements('LEGEND_ELEMENT')
        for legend in legends:legend.mapFrame=frame
        if not legends and 'Evidence notes' in texts:
            note=texts['Evidence notes'];legend=layout.createMapSurroundElement(arcpy.Point(note.elementPositionX,note.elementPositionY-1),'LEGEND',frame,name='Geological units legend')
            legend.title='Units';legend.setAnchor('TOP_LEFT_CORNER');legend.elementWidth=5;legend.elementHeight=5
            legends=[legend]
        for legend in legends:
            definition=legend.getDefinition('V3');definition.title='Geological units';definition.showTitle=True
            for item in definition.items:item.showLayerName=False;item.showHeading=False
            for item in [definition,*definition.items]:
                for attribute in ('titleSymbol','layerNameSymbol','labelSymbol','descriptionSymbol','headingSymbol'):
                    reference=getattr(item,attribute,None)
                    if reference and getattr(reference,'symbol',None):reference.symbol.fontFamilyName='Arial';reference.symbol.height=10 if attribute=='titleSymbol' else 9
            legend.setDefinition(definition)
        prefix=output/page['id'];layout.exportToPDF(str(prefix)+'.pdf',resolution=request.get('dpi',160),embed_fonts=True,georef_info=False);layout.exportToPNG(str(prefix)+'.png',resolution=request.get('dpi',160))
        pages.append({'id':page['id'],'map':map_.name,'layout':layout.name,'pdf':str(prefix)+'.pdf','png':str(prefix)+'.png','section':sliced})
    book_path=output/'section_atlas.pdf';book=arcpy.mp.PDFDocumentCreate(str(book_path))
    for page in pages:book.appendPages(page['pdf'])
    book.saveAndClose();base.exportToPAGX(str(output/'source_layout.pagx'))
    model_meta=json.loads(resolve_safe_path(root,request['modelPath']).read_text(encoding='utf-8'))
    geometry=json.loads(resolve_safe_path(root,request['geometryPath']).read_text(encoding='utf-8')) if request.get('geometryPath') else None
    if geometry:
        for name,file in geometry['datasets'].items():
            if dataset_digest(arcpy,file)!=geometry['datasetDigests'][name]:raise ValueError('GEOMETRY_DRIFT: drillhole data changed before scene assembly')
    scene_info=add_geology_scene(arcpy,project,model_meta,geometry)
    project.save();del project
    reopened=arcpy.mp.ArcGISProject(str(target))
    for page in pages:
        frame=reopened.listLayouts(page['layout'])[0].listElements('MAPFRAME_ELEMENT',request['mapFrameName'])[0]
        if frame.map.name!=page['map'] or any(l.isBroken for l in frame.map.listLayers()):raise ValueError('Saved section map binding or data source failed independent reopen')
    if sha(source)!=source_hash:raise ValueError('SOURCE_PROJECT_DRIFT: source template changed')
    manifest={'project':str(target),'book':str(book_path),'sourceProject':str(source),'sourceProjectSha256':source_hash,'pages':pages,'scene':scene_info,'visualReview':'REQUIRED','sourceProjectUnmodified':True,'sectionAxes':'station/elevation metres; 1:1 vertical scale','displayCanvas':{'wkid':3857,'geographicMeaning':False,'sectionFeatureCRS':'Unknown','pdfGeoreferencing':False}}
    write_json(output/'delivery_manifest.json',manifest)
    return {'batch':manifest,'outputs':[str(target),str(book_path),str(output/'delivery_manifest.json'),*(p[k] for p in pages for k in ('pdf','png'))],'verification_status':'unverified','persistence_status':'saved_and_reopened; independent_visual_review_required'}


def add_geology_scene(arcpy,project,meta,geometry=None):
    if geometry:
        info=add_generated_scene(arcpy,project,geometry,arcpy.SpatialReference(meta['wkid']))
        scene=project.listMaps(info['name'])[0];scene.name='Generated geology 3D';info['name']=scene.name
    else:
        scene=project.createMap('Generated geology 3D','SCENE');scene.spatialReference=arcpy.SpatialReference(meta['wkid'])
        d=scene.getDefinition('V3');d.defaultViewingMode='SceneLocal';d.elevationSurfaces=[]
        d.backgroundColor=arcpy.cim.CreateCIMObjectFromClassName('CIMRGBColor','V3');d.backgroundColor.values=[255,255,255,100];scene.setDefinition(d)
        for layer in list(scene.listLayers()):scene.removeLayer(layer)
        lower,upper=meta['bounds'];center=[(a+b)/2 for a,b in zip(lower,upper)];distance=max(50,math.dist(lower,upper)*2.25);h=distance*math.cos(math.radians(35))
        requested={'x':center[0]+h*math.sin(math.radians(35)),'y':center[1]-h*math.cos(math.radians(35)),'z':center[2]+distance*math.sin(math.radians(35)),'heading':35,'pitch':-35}
        camera=scene.defaultCamera
        for key,value in requested.items():setattr(camera,key.upper() if key in ('x','y','z') else key,value)
        scene.defaultCamera=camera;info={'name':scene.name,'cameraRequested':requested,'terrainAdded':False}
    palette=[[50,95,155,100],[66,142,109,100],[209,167,103,100],[164,111,145,100],[121,155,169,100]]
    for i,entry in enumerate(meta.get('meshes',[])):
        layer=scene.addDataFromPath(entry['multipatch']);layer.name='Unit '+str(entry['unitId'])+' '+next(c['name'] for c in meta['classes'] if c['id']==entry['unitId'])
        sym=layer.symbology;sym.renderer.symbol.color={'RGB':palette[i%len(palette)]};layer.symbology=sym
        d=layer.getDefinition('V3');d.layerElevation=None;d.featureElevationExpression='Shape.Z';layer.setDefinition(d)
    voxel=scene.addLayer(arcpy.mp.LayerFile(meta['outputs']['layer']))[0];voxel.name='Geological unit voxels';voxel.visible=not bool(meta.get('meshes'))
    lower=[min(a,b) for a,b in zip(meta['bounds'][0],info.get('minimum',meta['bounds'][0]))]
    upper=[max(a,b) for a,b in zip(meta['bounds'][1],info.get('maximum',meta['bounds'][1]))]
    center=[(a+b)/2 for a,b in zip(lower,upper)];distance=max(50,math.dist(lower,upper)*2.25);h=distance*math.cos(math.radians(35))
    requested={'x':center[0]+h*math.sin(math.radians(35)),'y':center[1]-h*math.cos(math.radians(35)),'z':center[2]+distance*math.sin(math.radians(35)),'heading':35,'pitch':-35}
    camera=scene.defaultCamera
    for key,value in requested.items():setattr(camera,key.upper() if key in ('x','y','z') else key,value)
    scene.defaultCamera=camera;info.update(minimum=lower,maximum=upper,cameraRequested=requested)
    return {**info,'voxelLayerName':voxel.name,'solidLayerNames':[l.name for l in scene.listLayers() if l.name.startswith('Unit ')],'nativeVisualCheck':'REQUIRED'}


def add_generated_scene(arcpy, project, geometry, sr):
    """Reuse the installed-Pro local-scene and fitted-camera conventions."""
    scene = project.createMap("Generated drillholes 3D", "SCENE")
    definition = scene.getDefinition("V3")
    definition.defaultViewingMode = "SceneLocal"
    # No implicit online terrain or height datum may be added to source Z.
    definition.elevationSurfaces = []
    definition.backgroundColor = arcpy.cim.CreateCIMObjectFromClassName("CIMRGBColor", "V3")
    definition.backgroundColor.values = [255, 255, 255, 100]
    scene.setDefinition(definition)
    scene.spatialReference = sr
    for layer in list(scene.listLayers()):
        scene.removeLayer(layer)
    vertices = []
    for name in ("traces", "lithology", "collars"):
        if name not in geometry["datasets"]:
            continue
        layer = scene.addDataFromPath(geometry["datasets"][name])
        layer.name = {"traces": "Generated survey traces ZM", "lithology": "Generated geological intervals", "collars": "Imported collars Z"}[name]
        definition = layer.getDefinition("V3")
        definition.layerElevation = None
        definition.featureElevationExpression = "Shape.Z"
        layer.setDefinition(definition)
        style_layer(layer, {"traces": [50, 95, 155, 100], "lithology": [66, 142, 109, 100], "collars": [36, 51, 59, 100]}[name], {"traces": 2.5, "lithology": 1.1, "collars": 6}[name])
        if name == "traces":
            vertices = [(p.X, p.Y, p.Z) for row in arcpy.da.SearchCursor(layer, ["SHAPE@"]) for part in row[0] for p in part if p]
    lower = [min(p[i] for p in vertices) for i in range(3)]
    upper = [max(p[i] for p in vertices) for i in range(3)]
    center = [(a + b) / 2 for a, b in zip(lower, upper)]
    distance = max(50, math.sqrt(sum(((b - a) / 2) ** 2 for a, b in zip(lower, upper))) * 4.5)
    h = distance * math.cos(math.radians(35))
    requested = {"x": center[0] + h * math.sin(math.radians(35)), "y": center[1] - h * math.cos(math.radians(35)),
                 "z": center[2] + distance * math.sin(math.radians(35)), "heading": 35, "pitch": -35}
    camera = scene.defaultCamera
    if camera.mode != "LOCAL":
        raise ValueError("Local scene camera was not established")
    for key, value in requested.items():
        setattr(camera, key.upper() if key in ("x", "y", "z") else key, value)
    scene.defaultCamera = camera
    return {"name": scene.name, "minimum": lower, "maximum": upper, "cameraRequested": requested,
            "heightExpression": "Shape.Z", "terrainAdded": False, "nativeVisualCheck": "REQUIRED"}


def batch_layout(arcpy, root, request):
    root = Path(root).resolve()
    source = resolve_safe_path(root, request["projectPath"])
    geometry_path = resolve_safe_path(root, request["geometryPath"])
    geometry = json.loads(geometry_path.read_text(encoding="utf-8"))
    receipt, tables = load_admitted(root, geometry["sourceReceipt"])
    for name, file in geometry["datasets"].items():
        if dataset_digest(arcpy, file) != geometry["datasetDigests"][name]:
            raise ValueError("GEOMETRY_DRIFT: persisted geometry changed after its verified generation")
    known = {row["hole_id"] for row in tables["collar"]}
    validate_pages(request["pages"], known)
    source_hash = sha(source)
    source_project = arcpy.mp.ArcGISProject(str(source))
    candidates = source_project.listLayouts(request["layoutName"])
    if len(candidates) != 1:
        raise ValueError("Exact unique source layout required")
    base = candidates[0]
    frames = base.listElements("MAPFRAME_ELEMENT", request["mapFrameName"])
    if len(frames) != 1 or base.pageUnits != "CENTIMETER":
        raise ValueError("Exact unique map frame and centimetre template required")
    text_names = {element.name for element in base.listElements("TEXT_ELEMENT")}
    for page in request["pages"]:
        if not set(page.get("texts", {})).issubset(text_names):
            raise ValueError("Unknown template text target; inspect actual layout before updating")
    output = resolve_safe_path(root, request["outputPath"], must_exist=False)
    output.mkdir(parents=True, exist_ok=False)
    target = output / "drillhole_atlas.aprx"
    source_project.saveACopy(str(target))
    del source_project
    project = arcpy.mp.ArcGISProject(str(target))
    base = project.listLayouts(request["layoutName"])[0]
    source_map = base.listElements("MAPFRAME_ELEMENT", request["mapFrameName"])[0].map
    base_title = next((t.text for t in base.listElements("TEXT_ELEMENT") if t.name == "Title"), None)
    sr = arcpy.SpatialReference(geometry["coordinateMetadata"]["wkid"])
    exports = []
    layer_names = {"collars": "Drill collars", "traces": "Survey traces (Z/M)", "lithology": "Logged intervals", "assay": "Assay intervals - raw Zn/Pb"}
    for page in request["pages"]:
        layout = project.copyItem(base, "A3_" + page["id"])
        layout.changePageSize(request.get("pageWidth", 42), request.get("pageHeight", 29.7), True)
        factor = layout.pageWidth / base.pageWidth
        page_map = project.copyItem(source_map, "DRILL_" + page["id"])
        frame = layout.listElements("MAPFRAME_ELEMENT", request["mapFrameName"])[0]
        frame.map = page_map
        added = {}
        chosen = set(page.get("holeIds", sorted(known)))
        clause = "hole_id IN (" + ",".join("'" + name.replace("'", "''") + "'" for name in sorted(chosen)) + ")"
        for name in ("assay", "traces", "lithology", "collars"):
            if name not in geometry["datasets"]:
                continue
            layer = page_map.addDataFromPath(geometry["datasets"][name])
            layer.name = layer_names[name]
            layer.definitionQuery = clause
            added[name] = layer
            if name == "assay":
                layer.visible = False
            else:
                style_layer(layer, {"collars": [36, 51, 59, 100], "traces": [50, 95, 155, 100], "lithology": [66, 142, 109, 100]}[name], {"collars": 6, "traces": 2.5, "lithology": 1.1}[name])
        added["traces"].showLabels = True
        label = added["traces"].listLabelClasses()[0]
        label.expression = "$feature.hole_id"
        shapes = [row[0] for row in arcpy.da.SearchCursor(added["traces"], ["SHAPE@"])]
        if len(shapes) != len(chosen):
            raise ValueError("Page layer filter count mismatch")
        xmin, xmax = min(s.extent.XMin for s in shapes), max(s.extent.XMax for s in shapes)
        ymin, ymax = min(s.extent.YMin for s in shapes), max(s.extent.YMax for s in shapes)
        pad = max(20, max(xmax - xmin, ymax - ymin) * .18)
        frame.camera.setExtent(arcpy.Extent(xmin - pad, ymin - pad, xmax + pad, ymax + pad))
        page_map.defaultCamera = frame.camera
        texts = {t.name: t for t in layout.listElements("TEXT_ELEMENT")}
        visible_counts = {name: int(arcpy.management.GetCount(layer)[0]) for name, layer in added.items()}
        defaults = {
            "Evidence notes": f"{len(chosen)} {'drillhole' if len(chosen) == 1 else 'drillholes'}\n{sum(1 for r in tables['survey'] if r['hole_id'] in chosen)} measured surveys\n{visible_counts.get('lithology', 0)} logged intervals\n{visible_counts.get('assay', 0)} assay intervals\n\nMinimum-curvature Z/M paths",
            "Limit notes": f"Regional background: 1:250k / 1M.\nNo subsurface fault plane / DEM.\nDrillhole VCS: {geometry['coordinateMetadata']['vertical_datum']}.\nNorth: {geometry['coordinateMetadata']['north_reference']}.\nRaw grades are retained, not estimated.",
            "Coordinate frame": f"Page {page['id']} | Source hole IDs: {', '.join(sorted(chosen))}",
            "Scale": f"Scale 1:{frame.camera.scale:,.0f}",
            "Revision": f"Drillhole workflow | {receipt.get('source_label', 'User-provided inputs')} | Editable source observations retained",
        }
        for name, value in {**defaults, **page.get("texts", {})}.items():
            texts[name].text = value
        if "Title" not in page.get("texts", {}) and texts["Title"].text != base_title:
            raise ValueError("Preserved user title changed")
        # Update the template's existing static scale graphic to the current camera.
        bars = layout.listElements("GRAPHIC_ELEMENT", "Scale bar")
        if len(bars) == 1:
            distance = scale_distance(frame.camera.scale)
            bars[0].elementWidth = distance * 100 / frame.camera.scale
            texts["Scale bar endpoint"].text = f"{distance:g} m"
            texts["Scale bar endpoint"].elementPositionX = bars[0].elementPositionX + bars[0].elementWidth - texts["Scale bar endpoint"].elementWidth / 2
        legend = layout.createMapSurroundElement(arcpy.Point(21.7 * factor, 10.1 * factor), "LEGEND", frame, None, "Drillhole key")
        legend.title = "DRILLHOLES"
        for item in list(legend.items):
            if item.name not in {layer_names[k] for k in added if k != "assay"}:
                legend.removeItem(item)
        legend.fittingStrategy = "AdjustFrame"
        legend_definition = legend.getDefinition("V3")
        legend_definition.showTitle = True
        for item in [legend_definition, *legend_definition.items]:
            for attribute in ("titleSymbol", "layerNameSymbol", "labelSymbol", "descriptionSymbol", "headingSymbol"):
                reference = getattr(item, attribute, None)
                if reference and getattr(reference, "symbol", None):
                    reference.symbol.fontFamilyName = "Arial"
                    reference.symbol.height = (10 if attribute == "titleSymbol" else 9) * factor
        legend.setDefinition(legend_definition)
        legend.elementWidth = 6 * factor
        legend.setAnchor("TOP_LEFT_CORNER")
        legend.elementPositionX, legend.elementPositionY = 21.7 * factor, 10.1 * factor
        prefix = output / page["id"]
        layout.exportToPDF(str(prefix) + ".pdf", resolution=request.get("dpi", 160), embed_fonts=True)
        layout.exportToPNG(str(prefix) + ".png", resolution=request.get("dpi", 160))
        exports.append({"id": page["id"], "map": page_map.name, "layout": layout.name, "holes": sorted(chosen), "counts": visible_counts,
                        "pageCentimetres": [layout.pageWidth, layout.pageHeight], "scale": frame.camera.scale,
                        "titlePreserved": "Title" not in page.get("texts", {}), "pdf": str(prefix) + ".pdf", "png": str(prefix) + ".png"})
    scene_info = add_generated_scene(arcpy, project, geometry, sr)
    book_file = output / "drillhole_atlas.pdf"
    book = arcpy.mp.PDFDocumentCreate(str(book_file))
    for page in exports:
        book.appendPages(page["pdf"])
    book.saveAndClose()
    base.exportToPAGX(str(output / "source_layout.pagx"))
    project.save()
    del project
    reopened = arcpy.mp.ArcGISProject(str(target))
    for page in exports:
        layout = reopened.listLayouts(page["layout"])[0]
        frame = layout.listElements("MAPFRAME_ELEMENT", request["mapFrameName"])[0]
        if frame.map.name != page["map"]:
            raise ValueError("Saved per-page map binding mismatch")
        for layer in frame.map.listLayers():
            if layer.isBroken:
                raise ValueError("Broken data link after independent reopen: " + layer.name)
    if sha(source) != source_hash:
        raise ValueError("SOURCE_PROJECT_DRIFT: original template changed during batch")
    manifest = {"project": str(target), "sourceProject": str(source), "sourceProjectSha256": source_hash,
                "geometryManifest": str(geometry_path), "geometryManifestSha256": sha(geometry_path),
                "pages": exports, "scene": scene_info, "book": str(book_file), "dataReferences": geometry["datasets"], "sourceReceipt": geometry["sourceReceipt"],
                "sourceProjectUnmodified": True, "independentProjectReopen": True, "visualReview": "REQUIRED", "limits": receipt["limits"]}
    write_json(output / "delivery_manifest.json", manifest)
    return {"batch": manifest, "outputs": [str(target), str(output / "delivery_manifest.json"), str(book_file), *(file for page in exports for file in (page["pdf"], page["png"]))],
            "verification_status": "unverified", "persistence_status": "saved_and_reopened; independent_visual_review_required"}
