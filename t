<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>تقرير دراسة جدوى - Castelo Branco</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); padding: 20px; min-height: 100vh; }
        .container { max-width: 1200px; margin: 0 auto; background: white; border-radius: 15px; box-shadow: 0 20px 60px rgba(0,0,0,0.3); overflow: hidden; }
        .header { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 50px 40px; text-align: center; }
        .header h1 { font-size: 2.5em; margin-bottom: 15px; text-shadow: 2px 2px 4px rgba(0,0,0,0.2); }
        .header p { font-size: 1.2em; opacity: 0.95; }
        .content { padding: 50px 40px; }
        .section { margin-bottom: 50px; }
        .section-title { font-size: 1.8em; color: #667eea; margin-bottom: 25px; padding-bottom: 15px; border-bottom: 3px solid #667eea; }
        .links-section { background: #f8f9fa; padding: 30px; border-radius: 10px; margin-bottom: 30px; }
        .link-item { margin: 15px 0; padding: 15px; background: white; border-left: 4px solid #667eea; border-radius: 5px; }
        .link-item label { font-weight: bold; color: #333; display: block; margin-bottom: 8px; }
        .link-item a { color: #667eea; text-decoration: none; word-break: break-all; transition: color 0.3s; }
        .link-item a:hover { color: #764ba2; text-decoration: underline; }
        .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin: 30px 0; }
        .stat-card { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 25px; border-radius: 10px; text-align: center; box-shadow: 0 10px 25px rgba(102, 126, 234, 0.3); }
        .stat-card h3 { font-size: 0.9em; opacity: 0.9; margin-bottom: 10px; }
        .stat-card .value { font-size: 1.8em; font-weight: bold; }
        .units-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 20px; margin: 30px 0; }
        .unit-card { border: 2px solid #ddd; border-radius: 10px; padding: 20px; transition: all 0.3s; background: white; }
        .unit-card:hover { border-color: #667eea; box-shadow: 0 10px 25px rgba(102, 126, 234, 0.15); transform: translateY(-5px); }
        .unit-card.recommended { border-color: #667eea; background: #f0f4ff; box-shadow: 0 10px 25px rgba(102, 126, 234, 0.2); }
        .unit-card h3 { color: #667eea; margin-bottom: 15px; font-size: 1.3em; }
        .unit-card .badge { display: inline-block; background: #667eea; color: white; padding: 5px 10px; border-radius: 20px; font-size: 0.8em; margin-bottom: 15px; }
        .unit-card .price { font-size: 1.6em; color: #667eea; font-weight: bold; margin: 10px 0; }
        .unit-card .details { font-size: 0.9em; color: #666; line-height: 1.8; margin: 15px 0; }
        .unit-card a { display: inline-block; background: #667eea; color: white; padding: 10px 15px; border-radius: 5px; text-decoration: none; margin-top: 10px; transition: background 0.3s; }
        .unit-card a:hover { background: #764ba2; }
        table { width: 100%; border-collapse: collapse; margin: 30px 0; background: white; box-shadow: 0 5px 15px rgba(0,0,0,0.1); border-radius: 10px; overflow: hidden; }
        table th { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 15px; text-align: right; font-weight: bold; }
        table td { padding: 12px 15px; border-bottom: 1px solid #eee; }
        table tr:hover { background: #f8f9fa; }
        .recommended-section { background: linear-gradient(135deg, rgba(102, 126, 234, 0.1) 0%, rgba(118, 75, 162, 0.1) 100%); padding: 30px; border-radius: 10px; border-left: 5px solid #667eea; margin: 30px 0; }
        .recommended-section h3 { color: #667eea; margin-bottom: 15px; }
        .footer { background: #f8f9fa; padding: 30px 40px; text-align: center; color: #666; border-top: 1px solid #eee; }
        .print-btn { background: #667eea; color: white; padding: 12px 25px; border: none; border-radius: 5px; cursor: pointer; font-size: 1em; margin: 20px auto; display: block; transition: background 0.3s; }
        .print-btn:hover { background: #764ba2; }
        @media print { body { background: white; } .container { box-shadow: none; } .print-btn { display: none; } }
        @media (max-width: 768px) { .header h1 { font-size: 1.8em; } .content { padding: 25px; } .units-grid { grid-template-columns: 1fr; } .stats-grid { grid-template-columns: repeat(2, 1fr); } }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📊 تقرير دراسة جدوى شامل</h1>
            <p>مشروع تأجير شقة 2+1 في Castelo Branco، البرتغال</p>
        </div>
        <div class="content">
            <div class="section">
                <h2 class="section-title">🔗 روابط البحث الرئيسية</h2>
                <div class="links-section">
                    <div class="link-item">
                        <label>Idealista - شقق T2 مرتبة من الأقل للأعلى:</label>
                        <a href="https://www.idealista.pt/en/arrendar-casas/castelo-branco/castelo-branco/com-apartamentos,t2/?ordem=precos-asc" target="_blank">https://www.idealista.pt/en/arrendar-casas/castelo-branco/castelo-branco/com-apartamentos,t2/?ordem=precos-asc</a>
                    </div>
                    <div class="link-item">
                        <label>Airbnb - شقق شهرية 2+ غرفة نوم:</label>
                        <a href="https://www.airbnb.com/s/Castelo-Branco--Portugal/homes" target="_blank">https://www.airbnb.com/s/Castelo-Branco--Portugal/homes</a>
                    </div>
                </div>
            </div>
            <div class="section">
                <h2 class="section-title">📈 الإحصائيات الأساسية</h2>
                <div class="stats-grid">
                    <div class="stat-card"><h3>أقل سعر</h3><div class="value">450€</div></div>
                    <div class="stat-card"><h3>أعلى سعر</h3><div class="value">830€</div></div>
                    <div class="stat-card"><h3>المتوسط</h3><div class="value">623.75€</div></div>
                    <div class="stat-card"><h3>عدد الوحدات</h3><div class="value">8</div></div>
                </div>
            </div>
            <div class="section">
                <h2 class="section-title">🏠 الوحدات المتاحة</h2>
                <div class="units-grid">
                    <div class="unit-card"><h3>1. Rua do Principe Perfeito</h3><span class="badge">أرخص</span><div class="price">450€/شهر</div><div class="details"><strong>المساحة:</strong> 70 م²<br><strong>الموقع:</strong> مركز المدينة</div><a href="https://www.idealista.pt/en/imovel/35034443/" target="_blank">عرض التفاصيل</a></div>
                    <div class="unit-card"><h3>2. T2 مجهز بالكامل</h3><div class="price">500€/شهر</div><div class="details"><strong>المساحة:</strong> 46 م²<br><strong>الموقع:</strong> مركز المدينة</div><a href="https://www.idealista.pt/en/imovel/33066495/" target="_blank">عرض التفاصيل</a></div>
                    <div class="unit-card recommended"><h3>3. مركز المدينة ⭐</h3><span class="badge">الأفضل</span><div class="price">520€/شهر</div><div class="details"><strong>المساحة:</strong> 70 م²<br><strong>المميزات:</strong> مجدد حديثاً، مفروش</div><a href="https://www.idealista.pt/en/imovel/32427648/" target="_blank">عرض التفاصيل</a></div>
                    <div class="unit-card"><h3>4. PRISM Center</h3><div class="price">650€/شهر</div><div class="details"><strong>المساحة:</strong> 98 م²<br><strong>المميزات:</strong> مجدد بالكامل</div><a href="https://www.idealista.pt/en/imovel/32927938/" target="_blank">عرض التفاصيل</a></div>
                    <div class="unit-card"><h3>5. T2 مفروش</h3><div class="price">650€/شهر</div><div class="details"><strong>المساحة:</strong> 70 م²<br><strong>المميزات:</strong> مفروش وشبه مجهز</div><a href="https://www.idealista.pt/en/imovel/33732792/" target="_blank">عرض التفاصيل</a></div>
                    <div class="unit-card"><h3>6. Rua da Senhora da Piedade</h3><div class="price">720€/شهر</div><div class="details"><strong>المساحة:</strong> 81 م²<br><strong>المميزات:</strong> حديثة جداً</div><a href="https://www.idealista.pt/en/imovel/35012757/" target="_blank">عرض التفاصيل</a></div>
                    <div class="unit-card"><h3>7. مجدد بالكامل</h3><div class="price">750€/شهر</div><div class="details"><strong>المساحة:</strong> 110 م²<br><strong>المميزات:</strong> مساحة كبيرة، فاخر</div><a href="https://www.idealista.pt/en/imovel/34912956/" target="_blank">عرض التفاصيل</a></div>
                    <div class="unit-card"><h3>8. S. Tiago - الفاخرة</h3><span class="badge">الأكبر</span><div class="price">830€/شهر</div><div class="details"><strong>المساحة:</strong> 115 م²<br><strong>الموقع:</strong> أفضل موقع</div><a href="https://www.idealista.pt/en/imovel/35018430/" target="_blank">عرض التفاصيل</a></div>
                </div>
            </div>
            <div class="section">
                <h2 class="section-title">🎯 السيناريو الموصى به</h2>
                <div class="recommended-section">
                    <h3>الوحدة المختارة: مركز المدينة - 520€/شهر</h3>
                    <table>
                        <tr><th>البند</th><th>القيمة</th></tr>
                        <tr><td>تكلفة الإيجار الشهرية</td><td>520€</td></tr>
                        <tr><td>السعر على Airbnb (متوسط)</td><td>1,450€/شهر</td></tr>
                        <tr><td>الربح الشهري (بدون مصاريف)</td><td>930€</td></tr>
                        <tr><td>الربح السنوي</td><td>11,160€</td></tr>
                        <tr><td>هامش الربح %</td><td>179%</td></tr>
                    </table>
                </div>
            </div>
        </div>
        <button class="print-btn" onclick="window.print()">🖨️ اطبع أو حول إلى PDF</button>
        <div class="footer">
            <p>تم إعداد هذا التقرير بتاريخ 31 مايو 2026</p>
            <p>يمكن تحويل هذه الصفحة إلى PDF من خلال Ctrl+P</p>
        </div>
    </div>
</body>
</html>
