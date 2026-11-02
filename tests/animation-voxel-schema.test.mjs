import test from 'node:test';
import assert from 'node:assert/strict';
import {authoringSchemas} from '../src/native_authoring.mjs';
const common={processId:1,mapUri:'scene',expectedDigest:'a'.repeat(64),seconds:0,confirm:true};
test('Native frames preserve time zones, ordered extents and typed values',()=>{
 const parse=(kind,value)=>authoringSchemas.animation_keyframe.safeParse({...common,kind,value});
 assert.equal(parse('Time',{start:'2024-02-29T12:00:00Z',end:'2024-02-29T12:00:10Z'}).success,true);
 assert.equal(parse('Time',{start:'2024-02-29T12:00:10Z',end:'2024-02-29T12:00:00Z'}).success,false);
 assert.equal(parse('Time',{start:'2024-02-29T12:00:00',end:'2024-02-29T12:00:10'}).success,false);
 assert.equal(parse('Range',{min:20,max:10}).success,false);
 assert.equal(parse('Camera',{x:0,y:0,scale:0}).success,false);
 assert.equal(parse('Layer',{layerUri:'layer',visible:true,transparency:101}).success,false);
});
test('Native filters require an explicit change or clear operation',()=>{
 const schema=authoringSchemas.animation_view_filter;
 assert.equal(schema.safeParse({processId:1,mapUri:'scene',confirm:true}).success,false);
 assert.equal(schema.safeParse({processId:1,mapUri:'scene',time:null,confirm:true}).success,true);
});
test('Voxel plane normals and variable identity are explicit',()=>{
 const base={processId:1,layerUri:'voxel',expectedDigest:'a'.repeat(64),name:'section',confirm:true};
 assert.equal(authoringSchemas.voxel_add_surface.safeParse({...base,kind:'Section',position:{x:0,y:0,z:0},normal:{x:0,y:0,z:0}}).success,false);
 assert.equal(authoringSchemas.voxel_add_surface.safeParse({...base,kind:'Section',position:{x:0,y:0,z:0},normal:{x:1,y:0,z:0}}).success,true);
 assert.equal(authoringSchemas.voxel_remove_surface.safeParse({...base,kind:'Isosurface'}).success,false);
});
