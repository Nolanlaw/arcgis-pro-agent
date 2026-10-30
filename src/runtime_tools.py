"""Installed ArcPy/DAML discovery; generic execution stays on staged datasets."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile


def validate_gp_request(root,request):
    root=Path(root).resolve()
    tool=request.get('tool','')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',tool):raise ValueError('Use the exact installed ListTools name, e.g. Buffer_analysis')
    if tool.lower()=='project_management':raise ValueError('USE_CHECKED_REPROJECT: use worker.reproject with explicit datum handling')
    output=Path(request['outputPath']).resolve()
    if not output.is_relative_to(root) or output.exists():raise ValueError('GP output must be new and staged inside the project')
    if str(output).lower() not in [str(Path(p).resolve()).lower() for p in request['parameters'] if isinstance(p,str)]:raise ValueError('Declared output must occur in GP parameters')
    for value in request['parameters']:
        if not isinstance(value,str):continue
        for item in value.split(';'):
            item=item.strip(' "\'')
            if re.search(r'[A-Za-z]:[\\/]|^\\\\',item) and not Path(item).resolve().is_relative_to(root):raise ValueError('Stage all absolute file parameters inside the project')
    return tool,output


def run_gp(arcpy,root,request):
    from tool_workflows import checked_environment
    environment=checked_environment(root,request.get('environment'))
    if 'outputCoordinateSystem' in environment:
        environment['outputCoordinateSystem']=arcpy.SpatialReference(environment['outputCoordinateSystem'])
    tool,output=validate_gp_request(root,request)
    if tool not in arcpy.ListTools():raise ValueError('Tool is not installed: '+tool)
    if arcpy.Exists(str(output)):raise ValueError('GP output already exists')
    workspace=Path(root)/'workspace';workspace.mkdir(exist_ok=True)
    params=arcpy.GetParameterInfo(tool)
    for i,p in enumerate(params):
        if p.direction=='Output' and i<len(request['parameters']):
            value=request['parameters'][i]
            if value not in (None,'','#') and isinstance(value,str):
                target=Path(value).resolve()
                if not target.is_relative_to(Path(root).resolve()) or arcpy.Exists(str(target)):raise ValueError('Every explicit GP output must be new and staged')
    execute=getattr(arcpy,tool,None)
    if execute is None:execute=getattr(arcpy.gp,tool)
    with arcpy.EnvManager(workspace=str(workspace),scratchWorkspace=str(workspace),overwriteOutput=False,**environment):
        result=execute(*request['parameters'])
    if not arcpy.Exists(str(output)) and not output.exists():raise ValueError('Tool returned without the declared output')
    return {'tool':tool,'outputs':[str(output)],'toolMessages':result.getMessages(),'environment':request.get('environment',{}),'verification_status':'unverified','persistence_status':'output_exists_requires_content_readback',
            'note':'Uses installed ArcPy and its license checks. Review parameters before execution; this same-user process is not a security sandbox.'}


def command_catalog(arcpy,query='',limit=100):
    base=Path(arcpy.GetInstallInfo()['InstallDir'])/'bin'
    files=sorted((base/'Extensions').rglob('*.daml'))
    types={'button','tool','comboBox','editBox','splitButton','customControl'}
    found={};errors=[];addins=[]
    def record(tree,source):
        for element in tree.iter():
            kind=element.tag.rsplit('}',1)[-1];identity=element.get('id')
            if kind not in types or not identity:continue
            caption=element.get('caption','')
            if query.lower() not in (identity+' '+caption).lower():continue
            entry={'id':identity,'caption':caption,'type':kind,'source':source,'execution':'requires live invoke_command CanExecute check and independent readback'}
            if identity not in found or ('zh-CN' in source and 'zh-CN' not in found[identity]['source']):found[identity]=entry
    for file in files:
        try:
            record(ET.parse(file),str(file))
        except (OSError,ET.ParseError) as exc:errors.append({'file':str(file),'error':str(exc)})
    import ctypes
    documents=ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None,5,None,0,documents)==0:
        for package in sorted((Path(documents.value)/'ArcGIS/AddIns/ArcGISPro').rglob('*.esriAddinX')):
            try:
                with zipfile.ZipFile(package) as archive:
                    configs=[i for i in archive.infolist() if i.filename.lower().endswith('config.daml') and i.file_size<=4*1024*1024]
                    for info in configs:record(ET.fromstring(archive.read(info)),str(package)+'!'+info.filename)
                    addins.append({'path':str(package),'configs':len(configs),'status':'declared; live load not checked'})
            except (OSError,ValueError,zipfile.BadZipFile,ET.ParseError) as exc:errors.append({'file':str(package),'error':str(exc)})
    return {'commands':list(found.values())[:limit],'matchingCount':len(found),'scannedDamlFiles':len(files),'installedAddins':addins,'parseErrors':errors,
            'note':'Installed DAML declarations only. Discovery does not establish availability, licensing, CanExecute or successful execution.'}
