from pathlib import Path
import pytest
from syncforge.importers.pluraleyes import read_pluraleyes, PluralEyesError
from syncforge.exporters.ezp import export_ezp
from syncforge.formats.ezp import EzpProject, g
from syncforge.formats.ezpcodec import parse


def sample_xml():
    f='''<file id="f1"><name>CAM_A.mp4</name><rate><timebase>60</timebase><ntsc>TRUE</ntsc></rate><duration>1000</duration><pathurl>file://localhost/E:/%D8%AA%D8%B3%D8%AA/CAM_A.mp4</pathurl></file>'''
    def clip(channel=None):
        sourcetrack=f'<sourcetrack><trackindex>{channel}</trackindex></sourcetrack>' if channel else ''
        return f'<clipitem><name>CAM_A.mp4</name><start>300</start><end>420</end><in>100</in><out>220</out>{f}{sourcetrack}</clipitem>'
    return f'''<xmeml version="4"><project><children><sequence><name>Synced</name><rate><timebase>60</timebase><ntsc>TRUE</ntsc></rate><media><video><track>{clip()}</track></video><audio><track>{clip(1)}</track><track>{clip(2)}</track></audio></media></sequence></children></project></xmeml>'''


def test_stereo_unicode_import_and_export(tmp_path):
    path=tmp_path/'input.xml';path.write_text(sample_xml(),encoding='utf-8')
    result=read_pluraleyes(path)
    assert [(t.name,len(t.clips)) for t in result.timeline.tracks] == [('V1',1),('A1',1)]
    c=result.timeline.tracks[0].clips[0]
    assert (c.start_frame,c.in_frame,c.duration)==(300,100,120)
    assert c.media.path == 'E:\\تست\\CAM_A.mp4'
    out=tmp_path/'out.ezp';export_ezp(result.timeline,out)
    project=EzpProject(out);root=parse(project.entries[project.sequence_names()[0]])[0]
    seq=g(root,'TimelineSequence')
    clips=[]
    for tl in g(seq,'AllTracks').children:
        lst=g(tl,'List')
        if lst is None:continue
        for track in lst.children:
            cl=g(g(track,'BODY'),'ClipList')
            if cl is not None: clips.extend(c for c in cl.children if g(g(c,'BODY'),'SourceName') and g(g(c,'BODY'),'SourceName').text()=='CAM_A.mp4')
    assert len(clips)==2
    assert all(g(g(c,'BODY'),'In').uint()==300 for c in clips)


@pytest.mark.parametrize('change', [
    lambda s:s.replace('<timebase>60</timebase>','<timebase>25</timebase>'),
    lambda s:s.replace('<trackindex>2</trackindex>','<trackindex>1</trackindex>'),
    lambda s:s.replace('<start>300</start>','<start>-1</start>',1),
    lambda s:s.replace('<out>220</out>','<out>200</out>',1),
    lambda s:s.replace('<track><clipitem>','<track><transitionitem/><clipitem>',1),
    lambda s:s.replace('<xmeml version="4">','<!DOCTYPE xmeml [<!ENTITY x "evil">]><xmeml version="4">'),
])
def test_unsupported_input_is_rejected(tmp_path, change):
    path=tmp_path/'input.xml';path.write_text(change(sample_xml()),encoding='utf-8')
    with pytest.raises(PluralEyesError):read_pluraleyes(path)


def test_one_frame_mismatch_warned(tmp_path):
    path=tmp_path/'input.xml';path.write_text(sample_xml().replace('<out>220</out>','<out>219</out>'),encoding='utf-8')
    result=read_pluraleyes(path)
    assert any('one frame' in w for w in result.warnings)
