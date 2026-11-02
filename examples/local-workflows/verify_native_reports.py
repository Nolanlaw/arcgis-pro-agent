"""Reopen the saved native authoring APRX and export its embedded subreport."""
from pathlib import Path
import json

root=Path(TASK['projectPath']).resolve()
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
project=arcpy.mp.ArcGISProject(str(root))
assert not project.listBrokenDataSources()
report=project.listReports('Grouped control report')[0]
sections=report.listSections()
assert len(sections)==2,[(s.name,type(s).__name__) for s in sections]
layer=project.listMaps('Authoring controls')[0].listLayers('Control observations')[0]
rows=list(arcpy.da.SearchCursor(layer,['SiteID','Region','DepthM']))
assert len(rows)==5 and sum(r[2] for r in rows)==1500
assert {k:sum(r[2] for r in rows if r[1]==k) for k in ['North','South']}=={'North':600,'South':900}
summary=list(arcpy.da.SearchCursor(str(root.parent/'summary.gdb/regional_summary'),['Region','DepthSum']))
assert sorted(summary)==[('North',600.0),('South',900.0)]
charts=layer.getDefinition('V3').charts
assert len(charts)==1
assert list(charts[0].series[0].fields)==['Region','DepthM']
assert list(charts[0].series[0].fieldAggregation)==['','sum']
pdf=arcpy.mp.CreateExportFormat('PDF',str(out/'grouped_with_subreport.pdf'))
pdf.embedFonts=True
report.export(pdf)
RESULT={'status':'passed','report':report.name,'sections':[{'name':s.name,'type':type(s).__name__} for s in sections],
 'detailRows':5,'groupSums':{'North':600,'South':900},'grandSum':1500,'childRows':summary,'chartCount':1,
 'project':str(root),'pdf':str(out/'grouped_with_subreport.pdf'),'projectSavedByReader':False}
OUTPUTS=[str(out/'grouped_with_subreport.pdf')]
