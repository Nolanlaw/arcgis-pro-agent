"""Synthetic, task-owned Python toolbox used for actual ArcPy integration tests."""
import os
import arcpy


class Toolbox:
    def __init__(self):
        self.label='Synthetic toolbox'
        self.alias='syntheticagent'
        self.tools=[MakePoint]


class MakePoint:
    def __init__(self):
        self.label='Create one synthetic point'
        self.description='Writes exactly one point to a caller-selected new output.'
        self.canRunInBackground=False

    def getParameterInfo(self):
        out=arcpy.Parameter(displayName='Output features',name='out_features',datatype='DEFeatureClass',parameterType='Required',direction='Output')
        return [out]

    def isLicensed(self): return True

    def execute(self,parameters,messages):
        target=parameters[0].valueAsText
        parent,name=os.path.split(target)
        arcpy.management.CreateFeatureclass(parent,name,'POINT',spatial_reference=arcpy.SpatialReference(26909))
        with arcpy.da.InsertCursor(target,['SHAPE@XY']) as cursor:
            cursor.insertRow([(500000,7000000)])
