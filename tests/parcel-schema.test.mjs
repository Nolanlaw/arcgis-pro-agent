import test from 'node:test';
import assert from 'node:assert/strict';
import {authoringSchemas,authoringReads} from '../src/native_authoring.mjs';

const base={processId:123,layerUri:'CIMPATH=Parcels/Fabric.json',expectedDigest:'a'.repeat(64),confirm:true};
test('Parcel changes require an explicit fabric, native record identity and current digest',()=>{
 assert.ok(authoringReads.includes('parcel_read'));
 const activate=authoringSchemas.parcel_activate_record;
 assert.equal(activate.safeParse({...base,recordGlobalId:'a record name'}).success,false);
 assert.equal(activate.safeParse({...base,recordGlobalId:'12345678-1234-4234-8234-123456789abc'}).success,true);
 assert.equal(activate.safeParse({...base,recordGlobalId:null}).success,true);
 assert.equal(activate.safeParse({...base,recordGlobalId:null,expectedDigest:'old'}).success,false);
 assert.equal(activate.safeParse({...base,recordGlobalId:null,confirm:false}).success,false);
 assert.equal(authoringSchemas.parcel_record_create.safeParse({...base,name:'Plan 1'}).success,false);
 assert.equal(authoringSchemas.parcel_record_create.safeParse({...base,name:'Plan 1',recordsLayerUri:'CIMPATH=Parcels/Records.json'}).success,true);
 assert.equal(authoringSchemas.parcel_build.safeParse({...base,recordGlobalId:'12345678-1234-4234-8234-123456789abc'}).success,false);
});
