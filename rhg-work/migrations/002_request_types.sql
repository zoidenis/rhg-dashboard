-- The kinds of request of the administration, with the fields each one asks for. Changed later in the database, not here.
INSERT INTO request_types(key,label_sq,label_en,fields) VALUES
('maintenance','Mirëmbajtje','Maintenance','[
 {"key":"area","sq":"Ku është problemi?","en":"Where is the problem?","type":"select","required":true,"options":[
   {"key":"kitchen","sq":"Kuzhinë","en":"Kitchen"},{"key":"floor","sq":"Sallë","en":"Floor"},{"key":"bar","sq":"Bar","en":"Bar"},{"key":"toilets","sq":"Tualete","en":"Toilets"},{"key":"outside","sq":"Jashtë","en":"Outside"},{"key":"other","sq":"Tjetër","en":"Other"}]},
 {"key":"equipment","sq":"Pajisja","en":"Equipment","type":"text"},
 {"key":"impact","sq":"A e ndalon punën?","en":"Does it stop work?","type":"select","required":true,"options":[
   {"key":"stops","sq":"Po, e ndalon","en":"Yes, it stops it"},{"key":"slows","sq":"E ngadalëson","en":"It slows it"},{"key":"no","sq":"Jo","en":"No"}]}]'),
('it','IT','IT','[
 {"key":"system","sq":"Sistemi ose pajisja","en":"System or device","type":"select","required":true,"options":[
   {"key":"pos","sq":"POS / arkë","en":"POS / till"},{"key":"network","sq":"Internet / rrjet","en":"Internet / network"},{"key":"printer","sq":"Printer","en":"Printer"},{"key":"account","sq":"Llogari / hyrje","en":"Account / sign-in"},{"key":"other","sq":"Tjetër","en":"Other"}]},
 {"key":"error","sq":"Çfarë shfaqet?","en":"What does it show?","type":"text"}]'),
('purchase','Blerje','Purchase','[
 {"key":"item","sq":"Çfarë duhet blerë?","en":"What is needed?","type":"text","required":true},
 {"key":"quantity","sq":"Sasia","en":"Quantity","type":"number","required":true},
 {"key":"needed_for","sq":"Për çfarë përdoret?","en":"What is it for?","type":"text"}]'),
('finance','Financë','Finance','[
 {"key":"topic","sq":"Tema","en":"Topic","type":"select","required":true,"options":[
   {"key":"invoice","sq":"Faturë","en":"Invoice"},{"key":"cash","sq":"Arkë / xhiro","en":"Cash / takings"},{"key":"payment","sq":"Pagesë","en":"Payment"},{"key":"other","sq":"Tjetër","en":"Other"}]},
 {"key":"reference","sq":"Numri i dokumentit","en":"Document number","type":"text"}]');
