import * as z from 'zod/v4';

const pid=z.number().int().positive(),name=z.string().min(1).max(255),uri=z.string().min(1);
const oid=z.string().regex(/^[0-9]+$/).refine(s=>BigInt(s)<=9223372036854775807n);
const snapModes=z.array(z.enum(['Point','End','Vertex','Edge','Midpoint','Intersection','Tangent','Face'])).max(8).refine(v=>new Set(v).size===v.length,{message:'Snap modes must be unique'});
const box=z.strictObject({xmin:z.number().finite(),ymin:z.number().finite(),xmax:z.number().finite(),ymax:z.number().finite()})
 .refine(v=>v.xmax>v.xmin&&v.ymax>v.ymin,{message:'Envelope must have positive width and height'});
export const helperActions=['ui_snapshot','ui_action','ui_capture','ui_window_action'];
export const authoringReads=['ui_snapshot','ui_capture','list_layout_elements','get_snapping','get_sketch','query_geometry','list_project_objects','get_project_object','task_info','knowledge_read','knowledge_query','exploration_list','surface_line_of_sight','animation_read','voxel_read','parcel_read'];
const coord3=z.strictObject({x:z.number().finite(),y:z.number().finite(),z:z.number().finite()});
const voxelBase={processId:pid,layerUri:uri,expectedDigest:z.string().regex(/^[a-f0-9]{64}$/),name,volumeIndex:z.number().int().nonnegative().default(0),confirm:z.literal(true)};
const nativeDigest=z.string().regex(/^[a-f0-9]{64}$/);
const timeWindow=z.strictObject({start:z.iso.datetime({offset:true}),end:z.iso.datetime({offset:true})}).refine(v=>Date.parse(v.end)>=Date.parse(v.start),{message:'Time end must be at or after start'});
const valueWindow=z.strictObject({min:z.number().finite(),max:z.number().finite()}).refine(v=>v.max>=v.min);
const frameBase={processId:pid,mapUri:uri,expectedDigest:nativeDigest,seconds:z.number().finite().min(0).max(604800),transition:z.enum(['Linear','FixedArc','Stepped']).default('Linear'),confirm:z.literal(true)};
const animationFrame=z.discriminatedUnion('kind',[
 z.strictObject({...frameBase,kind:z.literal('Camera'),value:z.strictObject({x:z.number().finite(),y:z.number().finite(),z:z.number().finite().optional(),heading:z.number().finite().min(-360).max(360).default(0),pitch:z.number().finite().min(-90).max(90).default(-90),roll:z.number().finite().min(-180).max(180).default(0),scale:z.number().finite().positive()})}),
 z.strictObject({...frameBase,kind:z.literal('Time'),value:timeWindow}),
 z.strictObject({...frameBase,kind:z.literal('Range'),value:valueWindow}),
 z.strictObject({...frameBase,kind:z.literal('Layer'),value:z.strictObject({layerUri:uri,visible:z.boolean(),transparency:z.number().min(0).max(100).default(0)})})
]);
const scenePosition=z.strictObject({x:z.number().finite(),y:z.number().finite(),z:z.number().finite(),heading:z.number().min(0).max(360).default(0),pitch:z.number().min(-90).max(90).default(0),roll:z.number().min(-180).max(180).default(0)});
const exploreParams=z.strictObject({position:scenePosition,targets:z.array(scenePosition).min(1).max(100).optional(),minimumDistance:z.number().nonnegative().default(0),maximumDistance:z.number().positive().default(1000),horizontalAngle:z.number().positive().max(360).default(90),verticalAngle:z.number().positive().max(180).default(90),width:z.number().positive().optional(),height:z.number().positive().optional(),depth:z.number().positive().optional(),radius:z.number().positive().optional(),cullDirection:z.enum(['Forward','Backward','Camera','Inward','Outward']).optional()}).refine(v=>v.maximumDistance>v.minimumDistance);
const graphIdent=z.string().regex(/^[A-Za-z][A-Za-z0-9_]{0,62}$/).refine(s=>!/^ESRI_/i.test(s));
const graphKey=z.string().min(1).max(128),graphRef=z.strictObject({type:graphIdent,key:graphKey});
const graphProps=z.record(graphIdent,z.union([z.string().max(255),z.number().finite(),z.boolean(),z.null()])).refine(v=>Object.keys(v).length<=32&&!Object.keys(v).some(k=>/^Agent(Key|Label)$/i.test(k)));
export const authoringDescriptions={
 parcel_read:'Read the exact native parcel fabric active record, record-layer URI, count, parcel types and digest. Does not change record history.',
 parcel_record_create:'Create one uniquely named native parcel record after comparing the fabric digest. Activation and saving remain explicit.',
 parcel_activate_record:'Activate an existing exact record GlobalID, or clear it with null, after comparing the native fabric context. This binds later parcel editing to the intended record.',
 parcel_build:'Build native parcels by the exact currently active record after comparing the fabric context digest. Read actual polygon/line/history results before saving edits.',
 voxel_read:'Read native voxel variable profiles, dimensions, slices, sections, isosurface values and an observed digest. Plane coordinates are returned in both voxel and world space.',
 voxel_set_view:'Select a native voxel variable and Volume/Surface visualization after comparing its digest. Read native readiness separately before creating an isosurface.',
 voxel_add_surface:'Add one named native voxel slice, section or continuous-variable isosurface after comparing the layer digest. Plane positions/normals are in world coordinates; source NetCDF stays unchanged.',
 voxel_remove_surface:'Remove one named voxel slice, section or isosurface after comparing the observed native exploration digest; preserve source values and other surfaces.',
 animation_read:'Read native camera/time/range/layer keyframes, duration and digest together with the current map-view time and range filters.',
 animation_create:'Create and activate a new named native animation, preserving existing named tracks. Keyframe writes require a named animation so saving/reopening retains them.',
 animation_keyframe:'Add one explicit native animation keyframe after comparing its observed digest. Existing frames at the same time are preserved; remove one explicitly before replacement.',
 animation_remove_keyframe:'Remove an exact keyframe index from an explicit native track after comparing the animation digest.',
 animation_view_filter:'Set or clear native view time/range filters and optionally read actual feature IDs through the same filters. Does not edit feature dates or attributes.',
 animation_export:'Export the explicit native map animation to a new MP4. Waits for the native export-finished event; inspect media duration and frames independently.',
 exploration_list:'Read native exploratory graphics from the explicit active scene, including IDs, positions, dimensions and parameter digests. Graphics last for this view lifetime.',
 exploration_create:'Create a native line of sight, viewshed, view dome or rectangular/sphere/cylinder/box slice in the explicit active scene. Positions use the scene CRS; no source features are edited.',
 exploration_remove:'Remove one exact native exploratory object only after comparing its observed parameter digest. Preserves source data and all other exploratory objects.',
 surface_line_of_sight:'Evaluate a sight line against an explicit native raster surface and return actual visibility, first obstruction and visible/invisible geometry. XY/Z use the active map CRS.',
 knowledge_create:'Create a new local file knowledge graph from explicit typed entities and directed relationships; identical keys deduplicate, conflicting duplicates or missing endpoints fail before file creation. Existing graphs are preserved.',
 knowledge_read:'Read persisted local knowledge-graph schema, typed records, counts and digest through the native public SDK.',
 knowledge_query:'Execute a bounded read-only openCypher MATCH query against a local file knowledge graph; no write clauses or implicit truncation.',
 knowledge_link_chart:'Create a new native Link Chart containing the explicit local knowledge graph entities and relationships; preserve existing maps and save the project separately.',
 list_project_objects:'List native reports, presentations and task items, with persistent URIs, page counts and CIM digests.',
 get_project_object:'Read a native report or presentation CIM and digest by an exact URI.',
 set_project_object_cim:'Apply a reviewed native report/presentation CIM after comparing its explicit observed digest; save separately.',
 create_presentation:'Create a new native presentation with explicit name/aspect ratio; preserve existing presentations.',
 presentation_add_page:'Append or insert a native blank/map/image/video presentation page and explicit transition/hold settings.',
 presentation_update_page:'Update timing and transition on an exact native page after comparing the presentation digest.',
 presentation_export:'Export a bound presentation to a new native PRSX or PDF file; verify exported pages separately.',
 open_project_object:'Open the exact report or presentation in a native Pro pane; opening alone is not business acceptance.',
 presentation_map_activation:'Activate or deactivate the map in the exact active presentation map page through the public SDK; preserves a different active page.',
 report_add_subreport:'Add an explicit existing report as a native subreport, comparing the current parent report digest.',
 task_import:'Import one reviewed staged .esriTasks file through the public native TaskAssistant factory.',
 task_export:'Export an exact native task GUID into a new staged directory; preserve the project and source file.',
 task_info:'Read native task names, GUIDs and descriptions for an explicit task item GUID.',
 query_geometry:'Read exact current geometry for explicit object IDs, including pending edits. Returns geometry JSON and measurements for up to 20 rows; never expands an empty selection to a full layer.',
 get_snapping:'Read actual Pro snapping enablement and active application snap modes.',
 get_sketch:'Read the active map tool and its current sketch geometry/digest. The sketch is separate from committed features and saved edits.',
 begin_sketch:'Start an explicit native agent sketch after comparing the current tool and empty sketch. Preserves nonempty existing sketches; no feature is committed or saved.',
 set_sketch:'Compare the observed tool ID and sketch digest, then replace or clear the active native sketch using public SDK methods. Feature commit and save are separate operations.',
 set_snapping:'Compare explicit expected snapping state, then update application snap modes. Changes affect Pro user preferences; retain the before state and restore after temporary work.',
 edit_geometry:'Run one atomic native geometry edit: modify, delete, split, reshape or merge explicit object IDs. Row geometries are compared before execution; merge attributes come from an explicit source row. Pending edits are not saved or discarded.',
 create_map:'Create a new map or scene in the bound project, without overwriting existing maps or saving the project.',
 create_layout:'Create a new layout with explicit page dimensions and units; preserve existing layouts and save separately.',
 list_layout_elements:'Read actual layout elements, names, types and bounds by layout URI.',
 layout_add_map_frame:'Add a named map frame connected to an explicit map URI in an existing layout.',
 layout_add_text:'Add a named text element with explicit page bounds and font size.',
 layout_add_legend:'Add a named legend connected to an explicit map-frame element.',
 layout_update_element:'Modify an unambiguous named layout element; compare the current project/layout context first.',
 layout_remove_element:'Remove only one unambiguous explicitly named layout element; no automatic project save.',
 ui_snapshot:'Read bounded UI Automation controls from this Pro process only. Password/credential values are redacted. Snapshot element IDs expire and bind observed control state.',
 ui_action:'Submit one UI Automation pattern action against a fresh snapshot element. Acceptance is not task completion: reconcile get_ui_result and inspect actual UI/data afterward. No global keys, pointer injection or credential controls.',
 ui_capture:'Capture one SDK-bound Pro window, with physical-pixel bounds, DPI and a short-lived frame ID. Read the returned image; a completed capture is not evidence the displayed content is correct.',
 ui_window_action:'Use a fresh captured Pro frame for a bounded pointer or key action. The target must already be foreground, unchanged and unobscured. No automatic activation or credential input. Reconcile get_ui_result and inspect actual UI/data afterward.'
};
export const authoringSchemas={
 parcel_read:z.strictObject({processId:pid,layerUri:uri}),
 parcel_record_create:z.strictObject({processId:pid,layerUri:uri,recordsLayerUri:uri,name,expectedDigest:nativeDigest,confirm:z.literal(true)}),
 parcel_activate_record:z.strictObject({processId:pid,layerUri:uri,recordGlobalId:z.uuid().nullable(),expectedDigest:nativeDigest,confirm:z.literal(true)}),
 parcel_build:z.strictObject({processId:pid,layerUri:uri,expectedDigest:nativeDigest,confirm:z.literal(true)}),
 voxel_read:z.strictObject({processId:pid,layerUri:uri}),
 voxel_set_view:z.strictObject({processId:pid,layerUri:uri,expectedDigest:nativeDigest,variable:uri,visualization:z.enum(['Volume','Surface']),confirm:z.literal(true)}),
 voxel_add_surface:z.discriminatedUnion('kind',[
  z.strictObject({...voxelBase,kind:z.literal('Slice'),position:coord3,normal:coord3.refine(v=>Math.hypot(v.x,v.y,v.z)>0)}),
  z.strictObject({...voxelBase,kind:z.literal('Section'),position:coord3,normal:coord3.refine(v=>Math.hypot(v.x,v.y,v.z)>0)}),
  z.strictObject({...voxelBase,kind:z.literal('Isosurface'),variable:uri,value:z.number().finite()})]),
 voxel_remove_surface:z.strictObject({...voxelBase,kind:z.enum(['Slice','Section','Isosurface']),variable:uri.optional()}).refine(v=>v.kind!=='Isosurface'||!!v.variable,{message:'Isosurface removal requires its variable'}),
 animation_read:z.strictObject({processId:pid,mapUri:uri}),
 animation_create:z.strictObject({processId:pid,mapUri:uri,name,expectedDigest:nativeDigest,confirm:z.literal(true)}),
 animation_keyframe:animationFrame,
 animation_remove_keyframe:z.strictObject({processId:pid,mapUri:uri,kind:z.enum(['Camera','Time','Range','Layer']),index:z.number().int().nonnegative(),expectedDigest:nativeDigest,confirm:z.literal(true)}),
 animation_view_filter:z.strictObject({processId:pid,mapUri:uri,time:timeWindow.nullable().optional(),range:valueWindow.nullable().optional(),rangeName:uri.optional(),layerUri:uri.optional(),confirm:z.literal(true)}).refine(v=>Object.hasOwn(v,'time')||Object.hasOwn(v,'range'),{message:'Provide a time or range filter, or explicit null to clear it'}),
 animation_export:z.strictObject({processId:pid,mapUri:uri,expectedDigest:nativeDigest,outputPath:z.string().min(1).regex(/\.mp4$/i),fps:z.number().int().min(1).max(120).default(10),width:z.number().int().min(64).max(8192).default(640),height:z.number().int().min(64).max(8192).default(360),confirm:z.literal(true)}),
 exploration_list:z.strictObject({processId:pid,mapUri:uri}),
 exploration_create:z.strictObject({processId:pid,mapUri:uri,kind:z.enum(['LineOfSight','Viewshed','ViewDome','SliceRectangle','SliceSphere','SliceCylinder','SliceBox']),parameters:exploreParams,confirm:z.literal(true)}).refine(v=>v.kind!=='LineOfSight'||!!v.parameters.targets,{message:'LineOfSight requires explicit targets'}).refine(v=>!['SliceRectangle','SliceBox'].includes(v.kind)||(v.parameters.width!==undefined&&v.parameters.height!==undefined),{message:'Rectangle/box slices require width and height'}).refine(v=>v.kind!=='SliceBox'||v.parameters.depth!==undefined,{message:'Box requires depth'}).refine(v=>!['SliceSphere','SliceCylinder'].includes(v.kind)||v.parameters.radius!==undefined,{message:'Sphere/cylinder requires radius'}).refine(v=>v.kind!=='SliceCylinder'||v.parameters.height!==undefined,{message:'Cylinder requires height'}).refine(v=>!v.kind.startsWith('Slice')||(v.kind==='SliceRectangle'?['Forward','Backward','Camera']:['Inward','Outward']).includes(v.parameters.cullDirection),{message:'Choose the matching explicit slice cull direction'}),
 exploration_remove:z.strictObject({processId:pid,mapUri:uri,analysisId:uri,expectedDigest:z.string().regex(/^[a-f0-9]{64}$/),confirm:z.literal(true)}),
 surface_line_of_sight:z.strictObject({processId:pid,mapUri:uri,layerUri:uri,observer:scenePosition,target:scenePosition}),
 knowledge_create:z.strictObject({processId:pid,outputPath:uri,entities:z.array(z.strictObject({type:graphIdent,key:graphKey,label:z.string().max(255),properties:graphProps.default({})})).min(1).max(10000),relationships:z.array(z.strictObject({type:graphIdent,key:graphKey,source:graphRef,target:graphRef,properties:graphProps.default({})})).max(10000),confirm:z.literal(true)}),
 knowledge_read:z.strictObject({processId:pid,path:uri,limit:z.number().int().min(1).max(10000).default(1000)}),
 knowledge_query:z.strictObject({processId:pid,path:uri,query:z.string().min(1).max(16384),limit:z.number().int().min(1).max(10000).default(1000)}),
 knowledge_link_chart:z.strictObject({processId:pid,path:uri,name,confirm:z.literal(true)}),
 list_project_objects:z.strictObject({processId:pid}),
 get_project_object:z.strictObject({processId:pid,kind:z.enum(['report','presentation']),objectUri:uri}),
 set_project_object_cim:z.strictObject({processId:pid,kind:z.enum(['report','presentation']),objectUri:uri,expectedDigest:z.string().regex(/^[a-f0-9]{64}$/),cimJson:z.string().min(1).max(4194304),confirm:z.literal(true)}),
 create_presentation:z.strictObject({processId:pid,name,width:z.number().int().min(1).max(100).default(16),height:z.number().int().min(1).max(100).default(9),confirm:z.literal(true)}),
 presentation_add_page:z.strictObject({processId:pid,objectUri:uri,expectedDigest:z.string().regex(/^[a-f0-9]{64}$/),pageType:z.enum(['blank','map','image','video']),mapUri:uri.optional(),path:uri.optional(),text:z.string().max(16384).optional(),insertIndex:z.number().int().min(-1).default(-1),holdTime:z.number().finite().min(0).max(3600).optional(),automatic:z.boolean().optional(),transition:z.enum(['None','Swipe','Fade','Fly']).optional(),transitionDuration:z.number().finite().min(0).max(60).optional(),confirm:z.literal(true)}).refine(v=>v.pageType==='map'?!!v.mapUri:!v.mapUri,{message:'Only a map page requires mapUri'}).refine(v=>['image','video'].includes(v.pageType)?!!v.path:!v.path,{message:'Only image/video pages require a staged path'}),
 presentation_update_page:z.strictObject({processId:pid,objectUri:uri,expectedDigest:z.string().regex(/^[a-f0-9]{64}$/),pageIndex:z.number().int().nonnegative(),holdTime:z.number().finite().min(0).max(3600).optional(),automatic:z.boolean().optional(),transition:z.enum(['None','Swipe','Fade','Fly']).optional(),transitionDuration:z.number().finite().min(0).max(60).optional(),confirm:z.literal(true)}).refine(v=>['holdTime','automatic','transition'].some(k=>v[k]!==undefined),{message:'Provide a page change'}),
 presentation_export:z.strictObject({processId:pid,objectUri:uri,format:z.enum(['prsx','pdf']),outputPath:uri,dpi:z.number().int().min(72).max(600).default(150),confirm:z.literal(true)}),
 open_project_object:z.strictObject({processId:pid,kind:z.enum(['report','presentation']),objectUri:uri}),
 presentation_map_activation:z.strictObject({processId:pid,objectUri:uri,activate:z.boolean()}),
 report_add_subreport:z.strictObject({processId:pid,kind:z.literal('report').default('report'),objectUri:uri,subreportUri:uri,expectedDigest:z.string().regex(/^[a-f0-9]{64}$/),insertIndex:z.number().int().min(-1).default(-1),confirm:z.literal(true)}).refine(v=>v.objectUri!==v.subreportUri,{message:'A report cannot contain itself'}),
 task_import:z.strictObject({processId:pid,path:uri,confirm:z.literal(true)}),
 task_export:z.strictObject({processId:pid,taskGuid:z.uuid(),outputPath:uri,confirm:z.literal(true)}),
 task_info:z.strictObject({processId:pid,taskGuid:z.uuid()}),
 get_cim:z.strictObject({processId:pid,layerUri:uri.optional(),layoutUri:uri.optional(),mapUri:uri.optional()}).refine(v=>[v.layerUri,v.layoutUri,v.mapUri].filter(Boolean).length===1,{message:'Choose exactly one layerUri, layoutUri or mapUri'}),
 set_cim:z.strictObject({processId:pid,layerUri:uri.optional(),layoutUri:uri.optional(),mapUri:uri.optional(),cimJson:z.string().min(1).max(4194304),confirm:z.literal(true)}).refine(v=>[v.layerUri,v.layoutUri,v.mapUri].filter(Boolean).length===1,{message:'Choose exactly one layerUri, layoutUri or mapUri'}),
 query_geometry:z.strictObject({processId:pid,layerUri:uri,objectIds:z.array(oid).min(1).max(20).refine(v=>new Set(v).size===v.length,{message:'Object IDs must be unique'})}),
 get_snapping:z.strictObject({processId:pid}),
 get_sketch:z.strictObject({processId:pid}),
 begin_sketch:z.strictObject({processId:pid,expectedToolId:uri,expectedSketchDigest:z.string().regex(/^[a-f0-9]{64}$/),geometryType:z.enum(['Point','Multipoint','Line','Polygon']),confirm:z.literal(true)}),
 set_sketch:z.strictObject({processId:pid,expectedToolId:uri,expectedSketchDigest:z.string().regex(/^[a-f0-9]{64}$/),mode:z.enum(['replace','clear']),geometryJson:z.string().min(1).max(1048576).optional(),confirm:z.literal(true)})
   .refine(v=>v.mode==='replace'?v.geometryJson!==undefined:v.geometryJson===undefined,{message:'replace requires geometryJson; clear accepts no replacement geometry'}),
 set_snapping:z.strictObject({processId:pid,expected:z.strictObject({enabled:z.boolean(),modes:snapModes}),enabled:z.boolean(),modes:snapModes,confirm:z.literal(true)}),
 edit_geometry:z.strictObject({processId:pid,layerUri:uri,mode:z.enum(['modify','delete','split','reshape','merge']),objectIds:z.array(oid).min(1).max(100),geometryJson:z.string().min(1).max(1048576).optional(),attributeSourceId:oid.optional(),confirm:z.literal(true)})
 .refine(v=>new Set(v.objectIds).size===v.objectIds.length,{message:'Object IDs must be unique'})
 .refine(v=>!['modify','split','reshape'].includes(v.mode)||typeof v.geometryJson==='string',{message:'modify, split and reshape require geometryJson'})
 .refine(v=>!['modify','reshape'].includes(v.mode)||v.objectIds.length===1,{message:'modify and reshape require one explicit object ID'})
 .refine(v=>v.mode!=='merge'||(v.objectIds.length>=2&&v.objectIds.includes(v.attributeSourceId)),{message:'Merge requires at least two IDs and an included attributeSourceId'})
 .refine(v=>!['delete','merge'].includes(v.mode)||v.geometryJson===undefined,{message:'Delete and merge do not accept replacement geometry'}),
 create_map:z.strictObject({processId:pid,name,mapType:z.enum(['Map','Scene']).default('Map'),confirm:z.literal(true)}),
 create_layout:z.strictObject({processId:pid,name,width:z.number().positive().finite(),height:z.number().positive().finite(),pageUnits:z.enum(['inches','millimeters']),confirm:z.literal(true)}),
 list_layout_elements:z.strictObject({processId:pid,layoutUri:uri}),
 layout_add_map_frame:z.strictObject({processId:pid,layoutUri:uri,mapUri:uri,name,envelope:box,cameraExtent:box.safeExtend({wkid:z.number().int().positive()}).optional(),confirm:z.literal(true)}),
 layout_add_text:z.strictObject({processId:pid,layoutUri:uri,name,text:z.string().max(65536),envelope:box,fontSize:z.number().positive().max(500).default(12),confirm:z.literal(true)}),
 layout_add_legend:z.strictObject({processId:pid,layoutUri:uri,mapFrameName:name,name,envelope:box,layerUris:z.array(uri).min(1).max(100).optional(),confirm:z.literal(true)}),
 layout_update_element:z.strictObject({processId:pid,layoutUri:uri,elementName:name,newName:name.optional(),text:z.string().max(65536).optional(),visible:z.boolean().optional(),locked:z.boolean().optional(),envelope:box.optional(),confirm:z.literal(true)})
 .refine(v=>['newName','text','visible','locked','envelope'].some(k=>k in v),{message:'Provide at least one element change'}),
 layout_remove_element:z.strictObject({processId:pid,layoutUri:uri,elementName:name,confirm:z.literal(true)}),
 ui_capture:z.strictObject({processId:pid,windowHandle:z.string().regex(/^[1-9][0-9]*$/).optional()}),
 ui_window_action:z.strictObject({processId:pid,frameId:uri,verb:z.enum(['click','double_click','right_click','drag','scroll','key','text']),
   x:z.number().int().nonnegative().optional(),y:z.number().int().nonnegative().optional(),endX:z.number().int().nonnegative().optional(),endY:z.number().int().nonnegative().optional(),
   delta:z.number().int().min(-12000).max(12000).refine(v=>v!==0).optional(),
   key:z.enum(['ENTER','ESC','TAB','SHIFT_TAB','SPACE','BACKSPACE','DELETE','LEFT','RIGHT','UP','DOWN','HOME','END','CTRL_A','CTRL_Z','CTRL_Y']).optional(),
   text:z.string().min(1).max(8192).optional(),confirm:z.literal(true)})
   .refine(v=>!['click','double_click','right_click','drag','scroll'].includes(v.verb)||(v.x!==undefined&&v.y!==undefined),{message:'Pointer actions require x and y coordinates'})
   .refine(v=>v.verb!=='drag'||(v.endX!==undefined&&v.endY!==undefined),{message:'Drag requires endX and endY coordinates'})
   .refine(v=>v.verb!=='scroll'||v.delta!==undefined,{message:'Scroll requires delta'})
   .refine(v=>v.verb!=='key'||v.key!==undefined,{message:'Key action requires an admitted key'})
   .refine(v=>v.verb!=='text'||v.text!==undefined,{message:'Text action requires text'}),
 ui_snapshot:z.strictObject({processId:pid,limit:z.number().int().min(1).max(500).default(250),maxDepth:z.number().int().min(1).max(20).default(12),rootAutomationId:z.string().min(1).max(255).optional()}),
 ui_action:z.strictObject({processId:pid,snapshotId:uri,elementId:uri,verb:z.enum(['invoke','set_value','focus','select','toggle','expand','collapse','scroll_into_view']),value:z.string().max(8192).optional(),confirm:z.literal(true)})
 .refine(v=>v.verb!=='set_value'||typeof v.value==='string',{message:'set_value requires a value'})
};
