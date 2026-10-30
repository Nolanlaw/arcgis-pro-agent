import * as z from 'zod/v4';

const pid=z.number().int().positive(),name=z.string().min(1).max(255),uri=z.string().min(1);
const oid=z.string().regex(/^[0-9]+$/).refine(s=>BigInt(s)<=9223372036854775807n);
const snapModes=z.array(z.enum(['Point','End','Vertex','Edge','Midpoint','Intersection','Tangent','Face'])).max(8).refine(v=>new Set(v).size===v.length,{message:'Snap modes must be unique'});
const box=z.strictObject({xmin:z.number().finite(),ymin:z.number().finite(),xmax:z.number().finite(),ymax:z.number().finite()})
 .refine(v=>v.xmax>v.xmin&&v.ymax>v.ymin,{message:'Envelope must have positive width and height'});
export const authoringReads=['ui_snapshot','list_layout_elements','get_snapping','query_geometry'];
export const authoringDescriptions={
 query_geometry:'Read exact current geometry for explicit object IDs, including pending edits. Returns geometry JSON and measurements for up to 20 rows; never expands an empty selection to a full layer.',
 get_snapping:'Read actual Pro snapping enablement and active application snap modes.',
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
 ui_action:'Submit one UI Automation pattern action against a fresh snapshot element. Acceptance is not task completion: reconcile get_ui_result and inspect actual UI/data afterward. No global keys, pointer injection or credential controls.'
};
export const authoringSchemas={
 get_cim:z.strictObject({processId:pid,layerUri:uri.optional(),layoutUri:uri.optional(),mapUri:uri.optional()}).refine(v=>[v.layerUri,v.layoutUri,v.mapUri].filter(Boolean).length===1,{message:'Choose exactly one layerUri, layoutUri or mapUri'}),
 set_cim:z.strictObject({processId:pid,layerUri:uri.optional(),layoutUri:uri.optional(),mapUri:uri.optional(),cimJson:z.string().min(1).max(4194304),confirm:z.literal(true)}).refine(v=>[v.layerUri,v.layoutUri,v.mapUri].filter(Boolean).length===1,{message:'Choose exactly one layerUri, layoutUri or mapUri'}),
 query_geometry:z.strictObject({processId:pid,layerUri:uri,objectIds:z.array(oid).min(1).max(20).refine(v=>new Set(v).size===v.length,{message:'Object IDs must be unique'})}),
 get_snapping:z.strictObject({processId:pid}),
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
 layout_add_map_frame:z.strictObject({processId:pid,layoutUri:uri,mapUri:uri,name,envelope:box,confirm:z.literal(true)}),
 layout_add_text:z.strictObject({processId:pid,layoutUri:uri,name,text:z.string().max(65536),envelope:box,fontSize:z.number().positive().max(500).default(12),confirm:z.literal(true)}),
 layout_add_legend:z.strictObject({processId:pid,layoutUri:uri,mapFrameName:name,name,envelope:box,confirm:z.literal(true)}),
 layout_update_element:z.strictObject({processId:pid,layoutUri:uri,elementName:name,newName:name.optional(),text:z.string().max(65536).optional(),visible:z.boolean().optional(),locked:z.boolean().optional(),envelope:box.optional(),confirm:z.literal(true)})
 .refine(v=>['newName','text','visible','locked','envelope'].some(k=>k in v),{message:'Provide at least one element change'}),
 layout_remove_element:z.strictObject({processId:pid,layoutUri:uri,elementName:name,confirm:z.literal(true)}),
 ui_snapshot:z.strictObject({processId:pid,limit:z.number().int().min(1).max(500).default(250),maxDepth:z.number().int().min(1).max(20).default(12)}),
 ui_action:z.strictObject({processId:pid,snapshotId:uri,elementId:uri,verb:z.enum(['invoke','set_value','focus','select','toggle','expand','collapse','scroll_into_view']),value:z.string().max(8192).optional(),confirm:z.literal(true)})
 .refine(v=>v.verb!=='set_value'||typeof v.value==='string',{message:'set_value requires a value'})
};
