from typing import List

def validate_seller_data(seller_data: dict) -> bool:
    """Sotuvchi ma'lumotlarini tekshirish"""
    required_fields = ['id', 'name']
    for field in required_fields:
        if not seller_data.get(field):
            return False
    
    # Raqamli maydonlarni tekshirish
    numeric_fields = ['sales_amount', 'sales_count']
    for field in numeric_fields:
        value = seller_data.get(field, 0)
        if not isinstance(value, (int, float)) or value < 0:
            return False
    
    return True

def sanitize_string(text: str, max_length: int = 100) -> str:
    """Stringni tozalash va uzunligini cheklash"""
    if not isinstance(text, str):
        return str(text)[:max_length]
    return text.strip()[:max_length]

def generate_progress_bar(completion_percent: float, length: int = 10) -> str:
    """Xavfsiz progress bar yaratish"""
    completion_percent = max(0, min(completion_percent, 999))
    
    filled = int(completion_percent / 100 * length)
    empty = max(0, length - filled)
    
    if completion_percent >= 100:
        bar = "█" * filled + "░" * empty
        color = "🟢"
    elif completion_percent >= 80:
        bar = "█" * filled + "░" * empty
        color = "🟡"
    elif completion_percent >= 50:
        bar = "█" * filled + "░" * empty
        color = "🟠"
    else:
        bar = "█" * filled + "░" * empty
        color = "🔴"
    
    return f"{color} {bar} {completion_percent:.0f}%"

def split_message(text: str, max_length: int = 4000) -> List[str]:
    """Uzun xabarlarni xavfsiz bo'lib yuborish"""
    if len(text) <= max_length:
        return [text]
    
    messages = []
    lines = text.split('\n')
    current_message = ""
    
    for line in lines:
        test_message = current_message + line + '\n'
        if len(test_message) <= max_length:
            current_message = test_message
        else:
            if current_message:
                messages.append(current_message.strip())
            
            # Agar bitta qator juda uzun bo'lsa
            if len(line) > max_length:
                words = line.split(' ')
                temp_line = ""
                for word in words:
                    if len(temp_line + word + ' ') <= max_length:
                        temp_line += word + ' '
                    else:
                        if temp_line:
                            messages.append(temp_line.strip())
                        temp_line = word + ' '
                current_message = temp_line + '\n'
            else:
                current_message = line + '\n'
    
    if current_message:
        messages.append(current_message.strip())
    
    return messages