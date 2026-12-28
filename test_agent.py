import importlib.util
import base64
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
 def test_universal_profile_preserves_factory_blocks_only_on_flashforge(self):
  start = "M190 S60\nM109 S220\nG90\nM83\nG1 X50 Y1 Z0.25 F4800\nG1 X70 E3 F900\n"
  end = "G1 E-3 F3600\nG0 X50 Y50 F30000\nM104 S0 ; turn off temperature\n"
  job = ("AD5X_START BED=60 EXTRUDER=220 TOOL=0 TRASH=0\n"
         f"AD5X_STOCK_START_BEGIN\n{start}AD5X_STOCK_START_END\n"
         "T0\nG1 X100 E1\nAD5X_END\n"
         f"AD5X_STOCK_END_BEGIN\n{end}AD5X_STOCK_END_END\n")
  mapping = a.mapping_from_params(self.params([2]), self.slots)
  self.assertEqual(a.adapt_gcode(job, "flashforge", mapping).decode(), start + "T0\nG1 X100 E1\n" + end)
  brasa = a.adapt_gcode(job, "moonraker", mapping, bed_leveling=True).decode()
  self.assertIn("SAVE_VARIABLE VARIABLE=use_trash_on_print VALUE=0\n"
                "PRINT_START BED=60 EXTRUDER=220 TOOL=2 LEVEL=1\nT2\n", brasa)
  self.assertTrue(brasa.endswith("G1 X100 E1\nPRINT_END\n"))
  self.assertNotIn("G1 X50 Y1", brasa)
  self.assertNotIn("AD5X_STOCK_", brasa)
  for damaged in (job.replace("AD5X_STOCK_START_END\n", ""),
                  job.replace("TRASH=0", "TRASH=9")):
   with self.assertRaises(ValueError):
    a.adapt_gcode(damaged, "moonraker", mapping)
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

 def test_brasa_copies_the_selected_plate_preview_if_gcode_has_none(self):
  image=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRmcAAAAASUVORK5CYII=')
  mapping=a.mapping_from_params(self.params([2]),self.slots)
  original='AD5X_START BED=60 EXTRUDER=220 TOOL=0\nAD5X_END\n'
  with tempfile.TemporaryDirectory() as folder:
   path=pathlib.Path(folder)/'plate.3mf'
   with zipfile.ZipFile(path,'w') as archive:
    archive.writestr('Metadata/plate_1.gcode',original)
    archive.writestr('Metadata/plate_2.gcode',original)
    archive.writestr('Metadata/plate_2_small.png',b'invalid image')
    archive.writestr('Metadata/plate_2.png',image)
   first,_=a.prepare_job(path,1,'moonraker',mapping,bed_leveling=False,start=False)
   second,_=a.prepare_job(path,2,'moonraker',mapping,bed_leveling=False,start=False)
   self.assertNotIn(b'thumbnail begin',first)
   block,marker,program=second.partition(b'; thumbnail end\n\n')
   self.assertTrue(marker)
   self.assertEqual(program,first)
   lines=block.splitlines()
   self.assertEqual(lines[0],f'; thumbnail begin 1x1 {len(base64.b64encode(image))}'.encode())
   self.assertEqual(base64.b64decode(b''.join(line[2:] for line in lines[1:])),image)
   self.assertEqual(a.embed_plate_thumbnail(second,path.read_bytes(),2),second)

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
  params=types.SimpleNamespace(task_bed_leveling=False,task_record_timelapse=True)
  with patch.object(a.http.client,'HTTPConnection',Connection):
   a.multipart_upload({'host':'printer','firmware':'moonraker'},'test.gcode',b';test',[],False,params)
  self.assertIn(b'name="print"\r\n\r\nfalse',recorded['data'])
  self.assertNotIn('timeLapseVideo',recorded)
  self.assertNotIn(b'timelapse',recorded['data'].lower())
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
  self.assertEqual(recorded['timeLapseVideo'],'false')
  self.assertEqual(recorded['gcodeToolCnt'],'2')
  self.assertEqual(json.loads(base64.b64decode(recorded['materialMappings'])),mapping)
  params.task_bed_leveling=False
  params.task_record_timelapse=True
  with patch.object(a.http.client,'HTTPConnection',Connection):
   a.multipart_upload({'host':'printer','firmware':'flashforge','serial':'example','access_code':'example'},'test.gcode',b';test',mapping,False,params)
  self.assertEqual(recorded['levelingBeforePrint'],'false')
  self.assertEqual(recorded['timeLapseVideo'],'true')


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
  self.assertIsNone(live['remaining_seconds'])

 def test_remaining_time_excludes_print_preparation(self):
  from unittest.mock import patch
  status={'print_stats':{'state':'printing','filename':'test.gcode','total_duration':600},
          'extruder':{'temperature':220,'target':220},'heater_bed':{'temperature':65,'target':65},
          'virtual_sdcard':{'progress':.2},'display_status':{'progress':.25},
          'gcode_macro _KILN_START_DONE':{'line':400}}
  with patch.object(a,'request_json',return_value={'result':{'status':status}}):
   live=a.snapshot({'firmware':'moonraker'})
  self.assertEqual((live['progress'],live['remaining_seconds']),(25,600))

 def test_brasa_camera_uses_the_enabled_local_chamber_feed(self):
  from unittest.mock import patch
  printer={'host':'192.0.2.10','firmware':'moonraker'}
  cameras=[
   {'name':'screen','enabled':True,'service':'iframe','stream_url':'/screen/'},
   {'name':'Display','enabled':True,'service':'mjpegstreamer','stream_url':'/screen/'},
   {'name':'Disabled','enabled':False,'service':'mjpegstreamer','stream_url':'/disabled'},
   {'name':'Remote','enabled':True,'service':'mjpegstreamer','stream_url':'//other.test/stream'},
   {'name':'Bed','enabled':True,'service':'mjpegstreamer-adaptive','stream_url':'/webcam/stream',
    'snapshot_url':'http://192.0.2.10/webcam/snapshot','rotation':180,'flip_horizontal':True},
  ]
  with patch.object(a,'request_json',return_value={'result':{'webcams':cameras}}) as get:
   self.assertEqual(a.chamber_camera(printer),{'name':'Bed','stream':'http://192.0.2.10/webcam/stream',
    'snapshot':'http://192.0.2.10/webcam/snapshot','rotation':180,'flip_x':True,'flip_y':False})
   get.assert_called_once_with(printer,'/server/webcams/list',timeout=2)

 def test_brasa_camera_supports_snapshot_only(self):
  from unittest.mock import patch
  printer={'host':'192.0.2.10','firmware':'moonraker'}
  cameras=[{'name':'Chamber','enabled':True,'service':'webrtc-camerastreamer',
            'stream_url':'/webrtc','snapshot_url':'/webcam/snapshot','rotation':45}]
  with patch.object(a,'request_json',return_value={'result':{'webcams':cameras}}):
   self.assertEqual(a.chamber_camera(printer),{'name':'Chamber','stream':None,'snapshot':'http://192.0.2.10/webcam/snapshot',
    'rotation':0,'flip_x':False,'flip_y':False})

 def test_latest_timelapse_videos_have_local_encoded_links(self):
  from unittest.mock import patch
  printer={'host':'192.0.2.10','firmware':'moonraker'}
  files=[{'path':'previous.mp4','modified':10,'size':200},
         {'path':'test 20 #1.mp4','modified':20,'size':300},
         {'path':'test 20 #1.jpg','modified':25,'size':100},
         {'path':'../test.mp4','modified':30,'size':210},
         {'path':'empty.mp4','modified':40,'size':0}]
  with patch.object(a,'request_json',return_value={'result':files}):
   self.assertEqual(a.timelapse_videos(printer),[
    {'name':'test 20 #1.mp4','url':'http://192.0.2.10/server/files/timelapse/test%2020%20%231.mp4',
     'preview':'http://192.0.2.10/server/files/timelapse/test%2020%20%231.jpg','modified':20,'size':300},
    {'name':'previous.mp4','url':'http://192.0.2.10/server/files/timelapse/previous.mp4',
     'preview':None,'modified':10,'size':200}])

 def test_removal_addresses_only_the_selected_video_and_preview(self):
  from unittest.mock import patch
  printer={'host':'192.0.2.10','firmware':'moonraker'}
  video={'name':'clip #1.mp4','modified':5,'preview':'http://192.0.2.10/clip%20%231.jpg'}
  with patch.object(a,'timelapse_videos',return_value=[video]), patch.object(a,'request_json') as ask:
   with self.assertRaises(ValueError):
    a.remove_timelapse(printer,'clip #1.mp4',4)
   ask.assert_not_called()
   a.remove_timelapse(printer,'clip #1.mp4',5)
  self.assertEqual([(call.args[1], call.kwargs['method']) for call in ask.call_args_list],
                   [('/server/files/timelapse/clip%20%231.mp4','DELETE'),
                    ('/server/files/timelapse/clip%20%231.jpg','DELETE')])

 def test_brasa_timelapse_captures_every_completed_orca_layer(self):
  job=(b'; total layer number: 2\nPRINT_START BED=65 EXTRUDER=220 TOOL=0\n'
       b';LAYER_CHANGE\nG1 X20 E1\nTIMELAPSE_TAKE_FRAME\n;LAYER_CHANGE\nG1 X22 E1\nPRINT_END\n')
  filmed=a.add_timelapse_commands(job,True)
  self.assertIn(b'G1 X20 E1\nBRASA_TIMELAPSE_FRAME LAYER=1\n;LAYER_CHANGE',filmed)
  self.assertIn(b'G1 X22 E1\nBRASA_TIMELAPSE_FRAME LAYER=2\nPRINT_END',filmed)
  self.assertNotIn(b'TIMELAPSE_TAKE_FRAME',filmed)
  self.assertNotIn(b'TIMELAPSE',a.add_timelapse_commands(filmed,False))
  with self.assertRaisesRegex(ValueError,'Marcas de camada'):
   a.add_timelapse_commands(job.replace(b'number: 2',b'number: 3'),True)

 def test_brasa_timelapse_preserves_the_slicers_retracted_state(self):
  job = (b'M83 ; relative extrusion\nPRINT_START BED=65 EXTRUDER=220 TOOL=0\n'
         b';LAYER_CHANGE\nG1 X20 E1\n;LAYER_CHANGE\nSET_PRINT_STATS_INFO CURRENT_LAYER=2\n'
         b';BEFORE_LAYER_CHANGE\nG1 E-.8 F1800\n;WIPE_START\nG1 X19 E-.2\n;WIPE_END\n'
         b'G1 Z.4\nG1 E1 F1800\nG1 X22 E1\nG1 E-.8 F1800\n;WIPE_START\nG1 X21\n;WIPE_END\n'
         b'EXCLUDE_OBJECT_END NAME=test\nM106 S0\nPRINT_END\n')
  filmed = a.add_timelapse_commands(job, True)
  self.assertIn(b';WIPE_END\nBRASA_TIMELAPSE_FRAME LAYER=1 RETRACTED=1 TRAVEL_RETRACT=1\nG1 Z.4', filmed)
  self.assertIn(b'G1 Z.4\nBRASA_TIMELAPSE_FRAME LAYER=1 RECOVER=1\nG1 E1 F1800', filmed)
  self.assertIn(b'M106 S0\nBRASA_TIMELAPSE_FRAME LAYER=2 RETRACTED=1\nPRINT_END', filmed)
  self.assertEqual(a.add_timelapse_commands(filmed, True), filmed)
  self.assertEqual(a.add_timelapse_commands(filmed, False), job)
  bare = job.replace(b';WIPE_START\nG1 X19 E-.2\n;WIPE_END\n', b'')
  self.assertIn(b'G1 E-.8 F1800\nBRASA_TIMELAPSE_FRAME LAYER=1 RETRACTED=1 TRAVEL_RETRACT=1\nG1 Z.4',
                a.add_timelapse_commands(bare, True))
  swap = job.replace(b'G1 Z.4\nG1 E1', b'G1 Z.4\nT1\nG1 E1')
  self.assertNotIn(b'TRAVEL_RETRACT', a.add_timelapse_commands(swap, True))
  self.assertNotIn(b'RECOVER=1', a.add_timelapse_commands(swap, True))

 def test_brasa_timelapse_keeps_the_legacy_position_if_retraction_is_uncertain(self):
  job = (b'M83\nPRINT_START BED=65 EXTRUDER=220 TOOL=0\n'
         b';LAYER_CHANGE\nG1 X20 E1\n;LAYER_CHANGE\nG1 E-.8 F1800\n'
         b';WIPE_START\nG1 X19 E.2\n;WIPE_END\nG1 X22 E1\nPRINT_END\n')
  for sample in (job, job.replace(b'M83', b'M82').replace(b'X19 E.2', b'X19 E-.2')):
   filmed = a.add_timelapse_commands(sample, True)
   self.assertIn(b'G1 X20 E1\nBRASA_TIMELAPSE_FRAME LAYER=1\n;LAYER_CHANGE', filmed)
   self.assertIn(b'G1 X22 E1\nBRASA_TIMELAPSE_FRAME LAYER=2\nPRINT_END', filmed)

 def test_brasa_print_switch_updates_capture_before_starting_job(self):
  from unittest.mock import patch
  printer={'host':'192.0.2.10','firmware':'moonraker'}
  idle={'result':{'status':{'print_stats':{'state':'cancelled'},'virtual_sdcard':{'is_active':False}}}}
  previous={'enabled':True,'parkhead':True,'camera':'Old','mode':'hyperlapse','autorender':False}
  responses=[{'result':previous},idle,{'result':{'enabled':False}},{'result':'ok'}]
  with patch.object(a,'request_json',side_effect=responses) as api:
   a.start_brasa_job(printer,'test.gcode',False)
  self.assertEqual(api.call_args_list[-2].args,(printer,'/machine/timelapse/settings',{'enabled':False}))
  self.assertEqual(api.call_args.args,(printer,'/printer/print/start',{'filename':'test.gcode'}))
  responses=[{'result':{'BRASA_TIMELAPSE_FRAME':'Capture'}},{'result':previous},idle,
             {'result':{'enabled':True}},{'result':'ok'}]
  with patch.object(a,'request_json',side_effect=responses) as api, patch.object(
       a,'chamber_camera',return_value={'name':'Bed'}) as camera:
   a.start_brasa_job(printer,'test.gcode',True)
   camera.assert_called_once_with(printer,preferred='Old',require_snapshot=True)
  settings=api.call_args_list[-2].args[-1]
  self.assertEqual(settings,{'enabled':True,'mode':'layermacro','parkhead':False,'autorender':True,'camera':'Bed'})

 def test_brasa_start_with_missing_optional_timelapse_service(self):
  from unittest.mock import call, patch
  from urllib.error import HTTPError
  printer = {'host': '192.0.2.10', 'firmware': 'moonraker'}
  settings = '/machine/timelapse/settings'
  idle_query = '/printer/objects/query?print_stats=state&virtual_sdcard=is_active'
  missing = HTTPError('http://192.0.2.10' + settings, 404, 'Not Found', None, None)
  idle = {'result': {'status': {'print_stats': {'state': 'complete'}, 'virtual_sdcard': {'is_active': False}}}}
  with patch.object(a, 'request_json', side_effect=[missing, idle, {'result': 'ok'}]) as api:
   a.start_brasa_job(printer, 'test.gcode', False)
  self.assertEqual(api.call_args_list, [call(printer, settings), call(printer, idle_query),
                                      call(printer, '/printer/print/start', {'filename': 'test.gcode'})])
  with patch.object(a, 'request_json', side_effect=[{'result': {'BRASA_TIMELAPSE_FRAME': 'Capture'}}, missing]) as api:
   with self.assertRaisesRegex(ValueError, 'timelapse está indisponível'):
    a.start_brasa_job(printer, 'test.gcode', True)
   self.assertEqual(api.call_args_list, [call(printer, '/printer/gcode/help'), call(printer, settings)])

 def test_print_timeline_preserves_stopped_phase_and_resets_on_retry(self):
  timeline=a.PrintTimeline()
  data={'filename':'test.gcode','job_state':'RUNNING','elapsed_seconds':2,'phase':('home',)}
  self.assertEqual(timeline.update(data)[0]['status'],'running')
  data.update(phase=('heat_bed','heat_nozzle'),elapsed_seconds=10)
  self.assertEqual([s['status'] for s in timeline.update(data)][:4],['done','running','running','pending'])
  data.update(job_state='CANCELLED',phase=(),elapsed_seconds=12)
  self.assertEqual([s['status'] for s in timeline.update(data)][:4],['done','stopped','stopped','pending'])
  data.update(job_state='RUNNING',phase=('home',),elapsed_seconds=1)
  self.assertEqual([s['status'] for s in timeline.update(data)][:4],['running','pending','pending','pending'])

 def test_print_timeline_recovers_observed_stages_from_disk(self):
  from unittest.mock import patch
  printer = {'host': '192.0.2.10', 'firmware': 'moonraker', 'discovery_id': 'brasa-fixture'}
  reading = {'filename': 'test.gcode', 'job_state': 'RUNNING', 'elapsed_seconds': 10,
             'phase': ('home',), 'started_at': 5}
  job = {'job_id': '000001', 'filename': 'test.gcode', 'status': 'in_progress',
         'start_time': 1234, 'total_duration': 10}
  with tempfile.TemporaryDirectory() as folder, patch.object(
      a, 'request_json', return_value={'result': {'jobs': [job]}}) as ask:
   path = pathlib.Path(folder, 'print-timelines.json')
   first = a.PrinterDirectory([printer], path)
   first.observe_print(printer, reading)
   reading.update(phase=('heat_bed', 'heat_nozzle'), elapsed_seconds=20)
   first.observe_print(printer, reading)
   ask.assert_called_once_with(printer, '/server/history/list?limit=1&order=desc', timeout=2)
   self.assertEqual(json.loads(path.read_text())['brasa-fixture']['observed'], ['home', 'heat_bed', 'heat_nozzle'])

   reloaded = a.PrinterDirectory([printer], path)
   reading.update(phase=(), elapsed_seconds=23)
   reloaded.observe_print(printer, reading)
   self.assertEqual([step['status'] for step in reading['timeline']][:4], ['done', 'running', 'running', 'pending'])

   job.update(status='cancelled', total_duration=26)
   reading.update(job_state='CANCELLED', elapsed_seconds=26.02, started_at=None)
   reopened = a.PrinterDirectory([printer], path)
   reopened.observe_print(printer, reading)
   self.assertEqual([step['status'] for step in reading['timeline']][:4], ['done', 'stopped', 'stopped', 'pending'])

 def test_print_timeline_ignores_other_printers_and_older_runs_of_same_file(self):
  from unittest.mock import patch
  printer = {'host': '192.0.2.10', 'firmware': 'moonraker'}
  other = {**printer, 'host': '192.0.2.11'}
  reading = {'filename': 'test.gcode', 'job_state': 'RUNNING', 'elapsed_seconds': 12,
             'phase': ('heat_bed',), 'started_at': 6}
  job = {'job_id': '000001', 'filename': 'test.gcode', 'status': 'in_progress', 'start_time': 1234}
  with tempfile.TemporaryDirectory() as folder, patch.object(
      a, 'request_json', return_value={'result': {'jobs': [job]}}):
   path = pathlib.Path(folder, 'print-timelines.json')
   initial = a.PrinterDirectory([printer, other], path)
   initial.observe_print(printer, reading)
   reading.update(phase=('layers',), elapsed_seconds=60)
   reloaded = a.PrinterDirectory([printer, other], path)
   reloaded.observe_print(other, reading)
   self.assertEqual(reading['timeline'][1]['status'], 'unobserved')
   job.update(start_time=1500)  # The server reused an ID after clearing its history.
   reading.update(started_at=100)
   reloaded.observe_print(printer, reading)
   self.assertEqual(reading['timeline'][1]['status'], 'unobserved')
   self.assertEqual(reading['timeline'][-1]['status'], 'running')

 def test_print_timeline_keeps_live_updates_with_bad_cache_and_unavailable_history(self):
  from unittest.mock import patch
  printer = {'host': '192.0.2.10', 'firmware': 'moonraker'}
  reading = {'filename': 'test.gcode', 'job_state': 'RUNNING', 'elapsed_seconds': 3,
             'phase': ('home',), 'started_at': 5}
  with tempfile.TemporaryDirectory() as folder, patch.object(a, 'request_json', side_effect=OSError):
   path = pathlib.Path(folder, 'print-timelines.json')
   path.write_text('{invalid')
   directory = a.PrinterDirectory([printer], path)
   directory.observe_print(printer, reading)
   self.assertEqual(reading['timeline'][0]['status'], 'running')
   reading.update(phase=('layers',), elapsed_seconds=60)
   directory.observe_print(printer, reading)
   self.assertEqual(reading['timeline'][0]['status'], 'done')

if __name__=='__main__':unittest.main()
