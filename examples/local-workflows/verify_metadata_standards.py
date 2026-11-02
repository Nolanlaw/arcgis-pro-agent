"""Parse standard XML directly, then reopen native imports and derive bounds from data."""
from pathlib import Path
import xml.etree.ElementTree as ET,json
from arcpy import metadata as md
root=Path(TASK['inputRoot']).resolve();gdb=root/'metadata.gdb';f=ET.parse(root/'FGDC_CSDGM.xml').getroot()
required=['idinfo/citation/citeinfo/origin','idinfo/citation/citeinfo/pubdate','idinfo/citation/citeinfo/title','idinfo/descript/abstract','idinfo/descript/purpose','idinfo/timeperd/timeinfo/sngdate/caldate','idinfo/status/progress','idinfo/status/update','idinfo/keywords/theme/themekey','idinfo/accconst','idinfo/useconst','metainfo/metd','metainfo/metstdn','metainfo/metstdv','metainfo/metc/cntinfo/cntorgp/cntorg']
missing=[p for p in required if not f.findtext(p)];assert not missing,missing
assert f.findtext('idinfo/citation/citeinfo/title')=='Coordinate control observations'
assert f.findtext('idinfo/citation/citeinfo/origin')=='Acceptance team'
assert f.findtext('metainfo/metstdv')=='FGDC-STD-001-1998'
xy=list(arcpy.da.SearchCursor(str(gdb/'observations'),['SHAPE@XY']));x=[r[0][0] for r in xy];y=[r[0][1] for r in xy];bounds=[min(x),min(y),max(x),max(y)]
fgdc=[float(f.findtext('idinfo/spdom/bounding/'+k)) for k in ['westbc','southbc','eastbc','northbc']];assert max(abs(a-b) for a,b in zip(bounds,fgdc))<1e-7,(bounds,fgdc)
iso=ET.parse(root/'ISO19139.xml').getroot();ns={'gmd':'http://www.isotc211.org/2005/gmd','gco':'http://www.isotc211.org/2005/gco'}
title=iso.findtext('.//gmd:identificationInfo//gmd:citation//gmd:title/gco:CharacterString',namespaces=ns);assert title=='Coordinate control observations',title
for p in ['gmd:contact//gmd:organisationName/gco:CharacterString','gmd:dateStamp/*','gmd:identificationInfo//gmd:abstract/gco:CharacterString','gmd:metadataStandardName/gco:CharacterString']:
 v=iso.findtext(p,namespaces=ns);assert v,(p,v)
ib=[float(iso.findtext('.//gmd:EX_GeographicBoundingBox/gmd:'+k+'/gco:Decimal',namespaces=ns)) for k in ['westBoundLongitude','southBoundLatitude','eastBoundLongitude','northBoundLatitude']];assert max(abs(a-b) for a,b in zip(bounds,ib))<1e-7
for standard in ['fgdc_csdgm','iso19139']:
 item=md.Metadata(str(gdb/('import_'+standard)));assert item.title=='Coordinate control observations' and 'synthetic' in item.description.lower()
RESULT={'status':'passed','FGDCRequiredIdentificationFields':len(required),'FGDCStandard':'FGDC-STD-001-1998','ISO19139Root':iso.tag,'independentGeographicBounds':bounds,'nativeRoundtripTitlesAndDescription':True};OUTPUTS=[]
