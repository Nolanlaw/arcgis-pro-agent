"""Read the original Melgar et al. miniSEED GNSS archive without changing it.

This estimates permanent offsets from unfiltered postprocessed 5 Hz data. Tail
dispersion is reported, not treated as an independent-sample standard error.
"""
from pathlib import Path
import io
import json
import zipfile
import numpy as np
from obspy import read, UTCDateTime

ORIGINS = {'M6.4': UTCDateTime('2019-07-04T17:33:49Z'),
           'M7.1': UTCDateTime('2019-07-06T03:19:53Z')}
CHANNELS = {'LYE': 'east', 'LYN': 'north', 'LYZ': 'up'}


def read_offsets(archive):
    observations = {}
    with zipfile.ZipFile(archive) as package:
        coordinates = {}
        for line in package.read('station_locations.txt').decode('utf8').splitlines():
            fields = line.split()
            if not fields or fields[0].startswith('#'):
                continue
            station, longitude, latitude, height = fields
            coordinates[station.lower()] = dict(longitude=float(longitude), latitude=float(latitude),
                                                publishedHeightM=float(height))
        for name in package.namelist():
            if not name.startswith('PostProcessed_5Hz/') or not name.endswith('.mseed') or '/._' in name:
                continue
            event = name.split('/')[1]
            if event not in ORIGINS:
                continue
            stream = read(io.BytesIO(package.read(name)), format='MSEED')
            assert len(stream) == 1 and not stream.get_gaps(), name
            trace = stream[0]; station = trace.stats.station.lower()
            if station not in coordinates or trace.stats.channel not in CHANNELS:
                continue
            assert trace.stats.delta == .2 and trace.stats.npts == {'M6.4': 751, 'M7.1': 901}[event], name
            assert abs(float(trace.stats.starttime-ORIGINS[event])+60.) < 1e-6, name
            seconds = trace.times() + float(trace.stats.starttime-ORIGINS[event])
            before = trace.data[(seconds >= -55.) & (seconds <= -5.)].astype(float)
            tail_end = float(trace.stats.endtime-ORIGINS[event])
            after = trace.data[(seconds >= tail_end-30.) & (seconds <= tail_end)].astype(float)
            assert len(before) >= 250 and len(after) >= 150
            assert np.all(np.isfinite(before)) and np.all(np.isfinite(after))
            offset = float(np.median(after)-np.median(before))
            dispersion = float(1.4826*np.median(np.abs(after-np.median(after))))
            component = CHANNELS[trace.stats.channel]
            observations.setdefault(station, {}).setdefault(event, {})[component] = dict(
                offsetM=offset, tailMADM=dispersion, preSamples=len(before), postSamples=len(after),
                postWindowSeconds=[tail_end-30., tail_end],
                source=name, startUTC=str(trace.stats.starttime), endUTC=str(trace.stats.endtime))
    rows = []
    for station, events in sorted(observations.items()):
        if not all(set(events.get(event, {})) == set(CHANNELS.values()) for event in ORIGINS):
            continue
        rows.append(dict(station=station, **coordinates[station], events=events,
            eastM=sum(events[event]['east']['offsetM'] for event in ORIGINS),
            northM=sum(events[event]['north']['offsetM'] for event in ORIGINS),
            upM=sum(events[event]['up']['offsetM'] for event in ORIGINS)))
    return dict(stations=rows, preWindowSeconds=[-55., -5.], postWindowSeconds={'M6.4': [60., 90.], 'M7.1': [90., 120.]},
        units='meters', time='UTC', source='10.5281/zenodo.3366342',
        positionAssumption='Published longitude/latitude treated as WGS84-compatible for an 80 m grid; source does not declare a detailed terrestrial frame',
        comparisonScope='Sum of two coseismic offsets. A later SAR acquisition also contains postseismic motion and atmospheric residuals.')


if __name__ == '__main__':
    import sys
    output = Path(sys.argv[2]); output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(read_offsets(Path(sys.argv[1])), indent=2), encoding='utf8')
