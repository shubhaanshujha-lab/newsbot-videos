import render, doodle
render.ensure_fonts()
brand={"name":"4th Column","site":"www.4thcolumn.in","color":"#c0392b"}
jobs=[("sketch_news","बस्तर में धान खरीदी शुरू, किसानों के लिए ज़रूरी जानकारी",["खरीदी केंद्रों पर धान की तौल शुरू हुई","किसान आधार और बैंक खाता साथ रखें","टोकन मोबाइल ऐप से पहले कटवा सकते हैं","भुगतान सीधे बैंक खाते में होगा"]),
      ("chalk_news","स्कूलों में सड़क सुरक्षा अभियान",["बच्चों को ज़ेबरा क्रॉसिंग से सड़क पार करना सिखाया गया","दोपहिया चलाते समय हेलमेट ज़रूरी","लाल बत्ती पर रुकने की शपथ ली गई","अभिभावकों से भी सहयोग की अपील"])]
for t,h,l in jobs:
    render.render({}, "", "") if False else None
    doodle.render_news({"template":t,"hook":h,"lines":l,"tag":"बस्तर"},brand,t+".mp4",None,None,[4.5,4.5,4.5,4.5,4.5,3],t.startswith("chalk"))
