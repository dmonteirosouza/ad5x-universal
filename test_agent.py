import importlib.util
import hashlib
import json
import types
import unittest
import io
import zipfile
import tempfile
import pathlib
spec=importlib.util.spec_from_file_location('agent',pathlib.Path(__file__).with_name('ad5x_universal.py'))
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
class AgentTests(unittest.TestCase):
 def setUp(self):
  self.slots=[{'id':i,'loaded':True,'material':'PLA','color':'#123456'} for i in range(4)]
 def params(self,mapping):
  return types.SimpleNamespace(ams_mapping=json.dumps(mapping),ams_mapping_info='[]')
 def test_slots_are_one_based_and_tools_do_not_compact(self):
  m=a.mapping_from_params(self.params([0,-1,2,1,0]),self.slots)
  self.assertEqual([(x['toolId'],x['slotId']) for x in m],[(0,1),(2,3),(3,2),(4,1)])
 def test_same_slot_for_two_colors_requires_an_explicit_sliced_pause(self):
  mappings=a.mapping_from_params(self.params([0,1,2,3,0]),self.slots)
  job='AD5X_START BED=60 EXTRUDER=220 TOOL=0\nT1\nT2\nT3\nT4\nAD5X_END\n'
  for firmware in ('moonraker','flashforge'):
   with self.subTest(firmware=firmware),self.assertRaisesRegex(ValueError,'A1.*filamentos 1 e 5'):
    a.adapt_gcode(job,firmware,mappings)
  prepared=a.mapping_from_params(self.params([0,1,2,3,-1]),self.slots)
  job=job.replace('T4\n','AD5X_PAUSE\nT0\n')
  for firmware,pause in (('moonraker','PAUSE'),('flashforge','M25')):
   with self.subTest(firmware=firmware):
    out=a.adapt_gcode(job,firmware,prepared).decode()
    self.assertIn(f'\nT1\nT2\nT3\n{pause}\nT0\n',out)
 def test_empty_and_invalid_are_rejected(self):
  self.slots[2]['loaded']=False
  for v in [[2],[4],[255],['1'],[-1]]:
   with self.assertRaises(ValueError):a.mapping_from_params(self.params(v),self.slots)
 def test_material_mismatch_is_rejected(self):
  p=self.params([0]);p.ams_mapping_info='[{"filamentType":"PETG"}]'
  with self.assertRaises(ValueError):a.mapping_from_params(p,self.slots)
 def test_both_firmwares_and_all_toolchanges(self):
  m=a.mapping_from_params(self.params([2,0]),self.slots)
  g='AD5X_START BED=60 EXTRUDER=220 TOOL=0\nG1 X10\nAD5X_TOOL TOOL=1\nAD5X_END\n'
  kiln=a.adapt_gcode(g,'moonraker',m).decode();ff=a.adapt_gcode(g,'flashforge',m).decode()
  self.assertIn('PRINT_START BED=60 EXTRUDER=220 TOOL=2',kiln);self.assertIn('\nT0\n',kiln)
  self.assertIn('G1 X50 Y1 Z0.25',ff);self.assertIn('\nT0\n',ff);self.assertIn('\nT1\n',ff)
  self.assertNotIn('\nAD5X_',ff);self.assertNotIn('\nAD5X_',kiln)
 def test_cross_firmware_legacy_is_rejected(self):
  m=a.mapping_from_params(self.params([0]),self.slots)
  for fw,g in [('flashforge','PRINT_START BED=60 EXTRUDER=220 TOOL=0'),('moonraker','M190 S60')]:
   with self.assertRaises(ValueError):a.adapt_gcode(g,fw,m)
 def test_leveling_capability_and_kiln_option(self):
  s=dict(slots=self.slots,state='IDLE',version='test',progress=0,filename='',
         nozzle=20,nozzle_target=0,bed=20,bed_target=0,current=0)
  self.assertEqual(a.status_payload(s)['print']['support_bed_leveling'],1)
  m=a.mapping_from_params(self.params([2]),self.slots)
  g='AD5X_START BED=60 EXTRUDER=220 TOOL=0\n'
  for level in (False,True):
   output=a.adapt_gcode(g,'moonraker',m,bed_leveling=level).decode()
   self.assertIn(f'PRINT_START BED=60 EXTRUDER=220 TOOL=2 LEVEL={int(level)}\n',output)

 def test_orca_reports_layers_to_brasa_only(self):
  mapping=a.mapping_from_params(self.params([2]),self.slots)
  src=('; total layer number: 2\nAD5X_START BED=60 EXTRUDER=220 TOOL=0\n'
       ';LAYER_CHANGE\nG1 Z.2\n; LAYER_CHANGE\nG1 Z.4\nAD5X_END\n')
  brasa=a.adapt_gcode(src,'moonraker',mapping,bed_leveling=True)
  self.assertIn(b'PRINT_START BED=60 EXTRUDER=220 TOOL=2 LEVEL=1\nSET_PRINT_STATS_INFO TOTAL_LAYER=2',brasa)
  self.assertIn(b';LAYER_CHANGE\nSET_PRINT_STATS_INFO CURRENT_LAYER=1\nG1 Z.2',brasa)
  self.assertIn(b'; LAYER_CHANGE\nSET_PRINT_STATS_INFO CURRENT_LAYER=2\nG1 Z.4',brasa)
  self.assertNotIn(b'SET_PRINT_STATS_INFO',a.adapt_gcode(src,'flashforge',mapping))
  self.assertNotIn(b'SET_PRINT_STATS_INFO',a.adapt_gcode(src.replace('number: 2','number: 3'),'moonraker',mapping))
  with_stats=src.replace('G1 Z.2','SET_PRINT_STATS_INFO CURRENT_LAYER=1\nG1 Z.2')
  self.assertEqual(a.adapt_gcode(with_stats,'moonraker',mapping).count(b'SET_PRINT_STATS_INFO'),1)
 def test_unmapped_tool_is_rejected(self):
  m=a.mapping_from_params(self.params([0]),self.slots)
  with self.assertRaises(ValueError):a.adapt_gcode('AD5X_START BED=60 EXTRUDER=220 TOOL=0\nT1','moonraker',m)
 def test_plate_selection(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d)/'test.3mf'
   with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED) as z:
    z.writestr('Metadata/plate_1.gcode','first');z.writestr('Metadata/plate_2.gcode','\ufeffsecond')
    z.writestr('Metadata/miniatura-ação.png',b'image')
   self.assertEqual(a.decode_job(p.read_bytes(),2),'second')
   with self.assertRaises(ValueError):a.decode_job(p.read_bytes(),3)
   gcode=p.with_suffix('.gcode')
   gcode.write_bytes(b'\xef\xbb\xbf; plain gcode')
   self.assertEqual(a.decode_job(gcode.read_bytes(),1),'; plain gcode')

 def test_prepare_preserves_flashforge_package_and_recalculates_checksum(self):
  mapping=a.mapping_from_params(self.params([2]),self.slots)
  with tempfile.TemporaryDirectory() as folder:
   file=pathlib.Path(folder)/'plate.gcode.3mf'
   with zipfile.ZipFile(file,'w') as z:
    z.writestr('Metadata/plate_1.gcode','AD5X_START BED=60 EXTRUDER=220 TOOL=0\nAD5X_END\n')
    z.writestr('Metadata/plate_1.gcode.md5','old')
    z.writestr('Metadata/slice_info.config','<config/>')
    z.writestr('Metadata/plate_1.png',b'preview')
   stock,suffix=a.prepare_job(file,1,'flashforge',mapping,bed_leveling=True,start=False)
   self.assertEqual(suffix,'.gcode.3mf')
   with zipfile.ZipFile(io.BytesIO(stock)) as z:
    gcode=z.read('Metadata/plate_1.gcode')
    self.assertIn(b'M190 S60\nM109 S220\nT0\n',gcode)
    self.assertNotIn(b'AD5X_',gcode)
    self.assertEqual(z.read('Metadata/plate_1.gcode.md5'),hashlib.md5(gcode).hexdigest().encode())
    self.assertEqual(z.read('Metadata/plate_1.png'),b'preview')
    self.assertEqual(z.read('Metadata/slice_info.config'),b'<config/>')
   brasa,suffix=a.prepare_job(file,1,'moonraker',mapping,bed_leveling=True,start=False)
   self.assertEqual(suffix,'.gcode')
   self.assertIn(b'PRINT_START BED=60 EXTRUDER=220 TOOL=2 LEVEL=1',brasa)
   with zipfile.ZipFile(file,'a') as z:
    z.writestr('Metadata/plate_2.gcode','AD5X_START BED=60 EXTRUDER=220 TOOL=0\nAD5X_END\n')
   with self.assertRaisesRegex(ValueError,'uma placa'):
    a.prepare_job(file,1,'flashforge',mapping,bed_leveling=False,start=False)

 def test_stock_upload_only_needs_a_sliced_package(self):
  mapping=a.mapping_from_params(self.params([0]),self.slots)
  with tempfile.TemporaryDirectory() as folder:
   file=pathlib.Path(folder)/'plate.gcode'
   file.write_text('AD5X_START BED=60 EXTRUDER=220 TOOL=0\n')
   with self.assertRaisesRegex(ValueError,'pacote 3MF'):
    a.prepare_job(file,1,'flashforge',mapping,bed_leveling=False,start=False)
   stock,suffix=a.prepare_job(file,1,'flashforge',mapping,bed_leveling=False,start=True)
   self.assertEqual(suffix,'.gcode')
   self.assertIn(b'M190 S60',stock)

 def test_orca_project_suffix_is_written_once_for_each_firmware(self):
  self.assertEqual(a.job_filename('Cupom teste.gcode.3mf','.gcode'), 'Cupom_teste.gcode')
  self.assertEqual(a.job_filename('Cupom teste.gcode.3mf','.gcode.3mf'), 'Cupom_teste.gcode.3mf')

 def test_upload_201_and_print_false(self):
  from unittest.mock import patch
  recorded={}
  class Connection:
   def __init__(self,*args,**kw):pass
   def putrequest(self,*args):recorded['request']=args
   def putheader(self,k,v):recorded[k]=v
   def endheaders(self):pass
   def send(self,data):recorded.setdefault('data',bytearray()).extend(data)
   def getresponse(self):return types.SimpleNamespace(status=201,read=lambda:b'{"print_started":false,"print_queued":false}')
   def close(self):pass
  params=types.SimpleNamespace(task_bed_leveling=False,task_record_timelapse=False)
  with patch.object(a.http.client,'HTTPConnection',Connection):
   a.multipart_upload({'host':'printer','firmware':'moonraker'},'test.gcode',b';test',[],False,params)
  self.assertIn(b'name="print"\r\n\r\nfalse',recorded['data'])
 def test_flashforge_upload_mapping_header(self):
  from unittest.mock import patch
  import base64
  recorded={}
  class Connection:
   def __init__(self,*args,**kw):pass
   def putrequest(self,*args):recorded['request']=args
   def putheader(self,k,v):recorded[k]=v
   def endheaders(self):pass
   def send(self,data):pass
   def getresponse(self):return types.SimpleNamespace(status=200,read=lambda:b'{"code":0}')
   def close(self):pass
  params=types.SimpleNamespace(task_bed_leveling=True,task_record_timelapse=False)
  mapping=a.mapping_from_params(self.params([2,-1,0]),self.slots)
  with patch.object(a.http.client,'HTTPConnection',Connection):
   a.multipart_upload({'host':'printer','firmware':'flashforge','serial':'example','access_code':'example'},'test.gcode',b';test',mapping,False,params)
  self.assertEqual(recorded['printNow'],'false')
  self.assertEqual(recorded['levelingBeforePrint'],'true')
  self.assertEqual(recorded['gcodeToolCnt'],'2')
  self.assertEqual(json.loads(base64.b64decode(recorded['materialMappings'])),mapping)
  params.task_bed_leveling=False
  with patch.object(a.http.client,'HTTPConnection',Connection):
   a.multipart_upload({'host':'printer','firmware':'flashforge','serial':'example','access_code':'example'},'test.gcode',b';test',mapping,False,params)
  self.assertEqual(recorded['levelingBeforePrint'],'false')


 def test_shutdown_is_not_reported_as_a_normal_pause(self):
  from unittest.mock import patch
  status={'print_stats':{'state':'paused','filename':'test.gcode'},'extruder':{'temperature':100,'target':255},'heater_bed':{'temperature':60,'target':0},'virtual_sdcard':{'progress':0.25},'webhooks':{'state':'shutdown'}}
  def response(printer,path,body=None,*,timeout):
   if 'lane_data' in path:return {'result':{'value':{'lane1':{'lane':'0','loaded':True,'material':'PLA','color':'#FFFFFF'}}}}
   return {'result':{'status':status}}
  with patch.object(a,'request_json',response):
   self.assertEqual(a.snapshot({'firmware':'moonraker'})['state'],'FAILED')

 def test_flashforge_fraction_is_reported_to_orca_as_a_percentage(self):
  from unittest.mock import patch
  payload={'status':'printing','firmwareVersion':'test','rightTemp':220,'rightTargetTemp':220,
           'platTemp':65,'platTargetTemp':65,'printProgress':0.383211,'printFileName':'test.gcode.3mf'}
  with patch.object(a,'request_json',return_value={'detail':payload}):
   state=a.snapshot({'firmware':'flashforge','serial':'example','access_code':'example'})
  self.assertEqual(a.status_payload(state)['print']['mc_percent'],38)

 def test_kiln_slot_presence_uses_the_live_sensor(self):
  from unittest.mock import patch
  status={
   'print_stats':{'state':'standby','filename':''},
   'extruder':{'temperature':29,'target':0},'heater_bed':{'temperature':29,'target':0},
   'virtual_sdcard':{'progress':0},'webhooks':{'state':'ready'},
   'ifs':{'connected':True,'loaded_channels':[1,2],'channel':2},
   'ifs_materials':{'slots':{'1':{'type':'PLA','color':'#FFFFFF'},'2':{'type':'PETG','color':'#000000'}}},
  }
  with patch.object(a,'request_json',return_value={'result':{'status':status}}) as get:
   live=a.snapshot({'firmware':'moonraker'})
   get.assert_called_once()
  self.assertEqual([(s['loaded'],s['material']) for s in live['slots']],
                   [(True,'PLA'),(True,'PETG'),(False,''),(False,'')])
  self.assertEqual(live['current'],1)
  self.assertIsNone(live['part_fan'])
  self.assertIsNone(live['elapsed_seconds'])
  self.assertIsNone(live['current_layer'])

 def test_moonraker_job_details_include_zero_fan_speed(self):
  from unittest.mock import patch
  status={
   'print_stats':{'state':'complete','filename':'test.gcode','total_duration':585.4,
                  'info':{'current_layer':5,'total_layer':5}},
   'extruder':{'temperature':39,'target':0},'heater_bed':{'temperature':43,'target':0},
   'virtual_sdcard':{'progress':1},'fan_generic fanM106':{'speed':0.0},
  }
  with patch.object(a,'request_json',return_value={'result':{'status':status}}) as request:
   live=a.snapshot({'firmware':'moonraker'})
  self.assertIn('fan_generic%20fanM106=speed',request.call_args.args[1])
  self.assertEqual((live['elapsed_seconds'],live['current_layer'],live['total_layers'],live['part_fan']),
                   (585.4,5,5,0))

if __name__=='__main__':unittest.main()
