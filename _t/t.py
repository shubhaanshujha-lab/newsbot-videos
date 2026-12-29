import render
render.ensure_fonts()
brand={"name":"4th Column","site":"4thcolumn.in","color":"#c0392b"}
job={"id":5,"template":"anchor_circle","hook":"बस्तर में धान खरीदी शुरू, किसानों के लिए ज़रूरी जानकारी","lines":["खरीदी केंद्रों पर धान की तौल शुरू हुई","टोकन मोबाइल ऐप से पहले कटवा सकते हैं","हर केंद्र पर पेयजल और छाया","भुगतान सीधे बैंक खाते में होगा"],"tag":"बस्तर","date":"29 दिसंबर 2026"}
render.render(job,brand,"circle.mp4",None,None,None,media=None)
