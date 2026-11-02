import test from 'node:test';
import assert from 'node:assert/strict';
import {authoringSchemas,authoringReads} from '../src/native_authoring.mjs';

const base={processId:123,mapUri:'CIMPATH=scene/scene.json',confirm:true};
const position={x:500000,y:4000000,z:10};
test('Exploration creation requires real geometry parameters and matching cull direction',()=>{
 const parse=(kind,parameters)=>authoringSchemas.exploration_create.safeParse({...base,kind,parameters:{position,...parameters}});
 assert.equal(parse('LineOfSight',{}).success,false);
 assert.equal(parse('LineOfSight',{targets:[{...position,x:500100}]}).success,true);
 assert.equal(parse('SliceRectangle',{width:20,height:10,cullDirection:'Inward'}).success,false);
 assert.equal(parse('SliceRectangle',{width:20,height:10,cullDirection:'Forward'}).success,true);
 assert.equal(parse('SliceBox',{width:20,height:10,cullDirection:'Outward'}).success,false);
 assert.equal(parse('SliceBox',{width:20,height:10,depth:5,cullDirection:'Outward'}).success,true);
 assert.equal(parse('SliceSphere',{radius:0,cullDirection:'Inward'}).success,false);
 assert.equal(parse('Viewshed',{minimumDistance:10,maximumDistance:5}).success,false);
 assert.equal(parse('Viewshed',{horizontalAngle:361}).success,false);
});
test('Native exploration read surfaces and CAS removal remain explicit',()=>{
 assert.ok(authoringReads.includes('surface_line_of_sight'));
 assert.ok(authoringReads.includes('exploration_list'));
 assert.equal(authoringSchemas.exploration_remove.safeParse({...base,analysisId:'1'}).success,false);
 assert.equal(authoringSchemas.surface_line_of_sight.safeParse({processId:123,mapUri:base.mapUri,observer:position,target:position}).success,false);
});
